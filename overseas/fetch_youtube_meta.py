#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补抓 YouTube 视频详情页的完整简介与发布日期。

搜索结果页里的简介是列表预览片段（约 140 字、以省略号结尾），发布时间也是
“2w ago”这类相对时间。审核要求数据里用完整简介和绝对时间，所以视频列表抓完后
再逐个打开视频页，从页面初始数据里取：
  title / description（完整简介）/ published（绝对日期，UTC）/ views / channel

输出一个 JSON：{video_id: {...}}，供 build_en_delivery.py --yt-meta 使用。
按 video_id 增量落盘，中断后重跑会跳过已抓到的视频。

用法：
  python fetch_youtube_meta.py --ids <video_id列表txt，每行一个> --out <事件目录>/raw/youtube/watch_meta.json
  python fetch_youtube_meta.py --yt <scrape_youtube_fast.py输出json，可多个> --out ...
"""
import os, json, argparse, re
from datetime import datetime, timezone
from playwright.sync_api import sync_playwright

JS_EXTRACT = r"""() => {
  const d = window.ytInitialData; if (!d) return null;
  const pr = window.ytInitialPlayerResponse || {}, vd = pr.videoDetails || {};
  // 页面渲染的 attributedDescription 会把长链接截成 “...”；播放器初始数据里的 shortDescription 才是完整简介
  const fullDesc = (vd.shortDescription || '').trim();
  const find = (o, key) => { if (!o || typeof o !== 'object') return null;
    if (o[key]) return o[key]; for (const k in o) { const r = find(o[k], key); if (r) return r; } return null; };
  const txt = (o) => (o && o.runs || []).map(x => x.text).join('') || (o && o.simpleText) || '';
  let pri = find(d, 'videoPrimaryInfoRenderer'), sec = find(d, 'videoSecondaryInfoRenderer');
  if (!pri || !sec) {
    // 短视频（Shorts）等页面用的是另一套结构：日期、播放量在 videoDescriptionHeaderRenderer，简介在 expandableVideoDescriptionBodyRenderer
    const hdr = find(d, 'videoDescriptionHeaderRenderer'), body = find(d, 'expandableVideoDescriptionBodyRenderer');
    if (!hdr) return null;
    let desc = '';
    if (body) {
      const pick = (o, depth) => {
        if (!o || typeof o !== 'object' || depth > 6 || desc) return;
        for (const k of Object.keys(o)) {
          const v = o[k];
          if (k !== 'descriptionPlaceholder' && /description|attribution|content|body/i.test(k)) {
            if (typeof v === 'string' && v.trim()) { desc = v; return; }
            if (v && typeof v === 'object' && typeof v.content === 'string' && v.content.trim()) { desc = v.content; return; }
          }
          pick(v, depth + 1);
          if (desc) return;
        }
      };
      pick(body, 0);
    }
    return {title: vd.title || document.title.replace(/\s*-\s*YouTube\s*$/, ''),
            date_text: txt(hdr.publishDate),
            views: txt(hdr.views).replace(/[^\d]/g, ''), views_text: txt(hdr.views),
            channel: vd.author || txt(hdr.channel), channel_id: vd.channelId || '', description: fullDesc || desc};
  }
  const vc = pri.viewCount && pri.viewCount.videoViewCountRenderer;
  const owner = sec.owner && sec.owner.videoOwnerRenderer;
  return {title: vd.title || txt(pri.title), date_text: txt(pri.dateText),
          views: vd.viewCount || (vc ? (vc.originalViewCount || '') : ''), views_text: vc ? txt(vc.shortViewCount) : '',
          channel: vd.author || (owner ? txt(owner.title) : ''), channel_id: vd.channelId || sec.channelId || '',
          description: fullDesc || ((sec.attributedDescription && sec.attributedDescription.content) || '')};
}"""

MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def parse_date(s):
    """“Nov 25, 2026”“Premiered Nov 25, 2026”“Streamed live on Nov 25, 2026” → “2026-11-25”。"""
    m = re.search(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4})", s or "")
    if not m or m.group(1) not in MONTHS:
        return None
    return f"{m.group(3)}-{MONTHS[m.group(1)]:02d}-{int(m.group(2)):02d}"


def load_out(path):
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))
    return {}


def main():
    ap = argparse.ArgumentParser(description="补抓 YouTube 视频页完整简介与发布日期")
    ap.add_argument("--ids", default=None, help="video_id 列表 txt，每行一个")
    ap.add_argument("--yt", nargs="*", default=[], help="scrape_youtube_fast.py 的输出 JSON（可多个）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--proxy", default=os.environ.get("VIDEO_PROXY", "http://127.0.0.1:7890").strip(),
                    help="代理地址；不需要代理时传 --proxy ''")
    ap.add_argument("--workers", type=int, default=1,
                    help="仅供参考：页面在单个浏览器内顺序打开。想提速可把 id 拆成几份，多开几个进程、各写各的 --out，再合并")
    args = ap.parse_args()

    ids = []
    if args.ids:
        ids += [ln.strip() for ln in open(args.ids, encoding="utf-8") if ln.strip()]
    for f in args.yt:
        yd = json.load(open(f, encoding="utf-8"))
        ids += [v["video_id"] for v in yd.get("videos", [])]
        ids += [c["video_id"] for c in yd.get("comments", [])]
    uniq, seen = [], set()
    for i in ids:
        if i and i not in seen:
            seen.add(i)
            uniq.append(i)
    ids = uniq

    out_path = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    meta = load_out(out_path)
    todo = [i for i in ids if not (meta.get(i, {}).get("description") or meta.get(i, {}).get("published"))]
    print(f"共 {len(ids)} 个视频，已抓 {len(ids) - len(todo)} 个，待抓 {len(todo)} 个", flush=True)
    if not todo:
        return 0

    def save():
        json.dump(meta, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    def grab(page, vid):
        page.goto(f"https://www.youtube.com/watch?v={vid}", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(2600)
        r = page.evaluate(JS_EXTRACT)
        if not r:
            r = page.evaluate(JS_EXTRACT)  # 偶发未渲染完，再取一次
        if not r or not (r.get("description") or r.get("date_text")):
            body = page.evaluate("() => document.body.innerText.slice(0, 400)")
            if "not a bot" in body or "before you continue" in body:
                raise RuntimeError("bot/consent 页面")
            return {"video_id": vid, "error": body[:120]}
        published = parse_date(r.get("date_text"))
        return {"video_id": vid, "title": r.get("title") or "", "description": r.get("description") or "",
                "date_text": r.get("date_text") or "", "published": published,
                "views": str(r.get("views") or ""), "channel": r.get("channel") or "",
                "channel_id": r.get("channel_id") or "",
                "meta_collected_at": datetime.now(timezone.utc).isoformat()}

    fails, n = [], 0
    with sync_playwright() as p:
        launch_kw = {"proxy": {"server": args.proxy}} if args.proxy else {}
        browser = p.chromium.launch(channel="msedge", headless=True, **launch_kw)
        # 时区设为 UTC：视频页上的日期按访问者时区显示，统一成 UTC 日期
        context = browser.new_context(viewport={"width": 1400, "height": 900}, locale="en-US",
                                      timezone_id="UTC")
        pages = [context.new_page()]
        cursor = 0
        try:
            while cursor < len(todo):
                batch = [(pages[k % len(pages)], todo[cursor + k]) for k in range(min(len(pages), len(todo) - cursor))]
                cursor += len(batch)
                for page, vid in batch:
                    try:
                        r = grab(page, vid)
                        if "error" in r:
                            # 连续请求时偶发返回空白页，稍等后重试一次
                            page.wait_for_timeout(8000)
                            try:
                                r = grab(page, vid)
                            except Exception as e:
                                r = {"video_id": vid, "error": str(e)[:120]}
                        if "error" in r:
                            fails.append(r)
                            print(f"  [失败] {vid}: {r['error'][:60]}", flush=True)
                            page.wait_for_timeout(5000)
                        else:
                            meta[vid] = r
                            n += 1
                    except Exception as e:
                        fails.append({"video_id": vid, "error": str(e)[:120]})
                        print(f"  [失败] {vid}: {str(e)[:80]}", flush=True)
                        page.wait_for_timeout(5000)
                page.wait_for_timeout(1500)
                if n % 15 < len(batch):
                    save()
                    print(f"[{datetime.now():%H:%M:%S}] 进度 {cursor}/{len(todo)}，成功 {n}", flush=True)
        finally:
            save()
            browser.close()

    fails_path = os.path.splitext(out_path)[0] + "_fails.json"
    json.dump(fails, open(fails_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"完成：成功 {n}，失败 {len(fails)}（见 {fails_path}），共 {len(meta)} 条 -> {out_path}", flush=True)
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
