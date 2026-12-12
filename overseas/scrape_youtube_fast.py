#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""YouTube 采集（优化版）：搜索视频 + 抓评论 + 缩略图并发下载，边抓边落盘。

优化点（针对 600s 超时问题）：
1) 搜索阶段完成立即写一次 JSON（视频数据先落盘，不再等评论/缩略图）；
2) 评论抓取 details 默认 20，抓完立即再写一次；
3) 缩略图用 ThreadPoolExecutor 并发下载（8 线程），单张 10s 超时；
4) 全程 try/finally，任何阶段异常都保证已抓数据落盘。

用法：
  python scrape_youtube_fast.py --queries-file <词文件> --max 150 --details 25 --out <输出json>
"""
import os, sys, json, argparse, hashlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

HERE = Path(os.path.dirname(os.path.abspath(__file__)))


def log(*a):
    print(f"[{datetime.now():%H:%M:%S}]", *a, flush=True)


JS_EXTRACT_VIDEOS = r"""() => {
  const r = window.ytInitialData; if(!r) return [];
  const out=[]; const seen=new Set();
  const txt=(o)=> (o&&o.runs||[]).map(x=>x.text).join('') || (o&&o.simpleText)||'';
  const walk=(o)=>{
    if(!o||typeof o!=='object')return;
    if(o.videoRenderer){
      const v=o.videoRenderer;
      if(!seen.has(v.videoId)){
        seen.add(v.videoId);
        const thumbs=(v.thumbnail&&v.thumbnail.thumbnails)||[];
        const desc=(v.detailedMetadataSnippets||[]).map(s=>txt(s.snippetText)).join(' ');
        out.push({video_id:v.videoId,title:txt(v.title),channel:txt(v.ownerText),
          published:txt(v.publishedTimeText),views:txt(v.viewCountText),
          length:txt(v.lengthText),description:desc,
          thumb:thumbs.length?thumbs[thumbs.length-1].url:null,
          url:'https://www.youtube.com/watch?v='+v.videoId});
      }
    }
    for(const k in o) walk(o[k]);
  };
  walk(r); return out;
}"""

JS_EXTRACT_COMMENTS = r"""() => {
  const out=[]; const seen=new Set();
  document.querySelectorAll('ytd-comment-renderer, ytd-comment-view-model').forEach(el=>{
    const bodyEl=el.querySelector('#content-text, .content-text');
    const authorEl=el.querySelector('#author-text, #author-name, ytd-author-name');
    const dateEl=el.querySelector('#published-time-text, .published-time-text');
    const likeEl=el.querySelector('#vote-count-middle, #vote-count, .vote-count');
    const body=bodyEl?bodyEl.innerText.trim():'';
    if(body && !seen.has(body)){
      seen.add(body);
      out.push({text:body,
        author:authorEl?authorEl.innerText.trim():'',
        published:dateEl?dateEl.innerText.trim():'',
        likes:likeEl?likeEl.innerText.trim():''});
    }
  });
  return out;
}"""


def save(out, queries, videos, comments):
    out.parent.mkdir(parents=True, exist_ok=True)
    result = {"query": queries, "scraped_at": datetime.now().isoformat(),
              "method": "playwright real Edge (fast, incremental save)",
              "count": len(videos), "comment_count": len(comments),
              "videos": videos, "comments": comments}
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--queries-file", required=True)
    ap.add_argument("--max", type=int, default=150)
    ap.add_argument("--details", type=int, default=25)
    ap.add_argument("--proxy", default=os.environ.get("VIDEO_PROXY", "http://127.0.0.1:7890").strip(),
                    help="代理地址；不需要代理时传 --proxy ''")
    ap.add_argument("--out", required=True)
    ap.add_argument("--img-dir", default=None)
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    queries = [q.strip() for q in Path(args.queries_file).read_text(encoding="utf-8").splitlines()
               if q.strip() and not q.startswith("#")]
    out = Path(args.out)
    img_dir = Path(args.img_dir or out.parent.parent.parent / "media" / "images")
    img_dir.mkdir(parents=True, exist_ok=True)
    log(f"检索式 {len(queries)} 条，输出 {out}")

    videos, comments = [], []
    try:
        with sync_playwright() as p:
            launch_kw = {"proxy": {"server": args.proxy}} if args.proxy else {}
            browser = p.chromium.launch(channel="msedge", headless=True, **launch_kw)
            context = browser.new_context(viewport={"width": 1400, "height": 900}, locale="en-US")
            page = context.new_page()

            # ---- 阶段1：搜索视频 ----
            for qi, q in enumerate(queries, 1):
                log(f"[{qi}/{len(queries)}] {q}")
                url = "https://www.youtube.com/results?search_query=" + quote(q)
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=45000)
                    page.wait_for_timeout(2200)
                    for _ in range(2):
                        page.mouse.wheel(0, 3000)
                        page.wait_for_timeout(900)
                    batch = page.evaluate(JS_EXTRACT_VIDEOS)
                except Exception as e:
                    log(f"  err: {str(e)[:60]}")
                    batch = []
                before = len(videos)
                have = {v["video_id"] for v in videos}
                for v in batch:
                    if v["video_id"] in have:
                        continue
                    v["query"] = q
                    have.add(v["video_id"])
                    videos.append(v)
                log(f"  +{len(videos) - before}（累计 {len(videos)}）")
                if len(videos) >= args.max:
                    break
            videos = videos[:args.max]
            save(out, queries, videos, comments)  # 第一次落盘
            log(f"✓ 视频已落盘 {len(videos)} 条")

            # ---- 阶段2：抓评论（限量，简化滚动）----
            for i, v in enumerate(videos[:args.details], 1):
                try:
                    page.goto(v["url"], wait_until="domcontentloaded", timeout=40000)
                    page.wait_for_timeout(3500)
                    for _ in range(3):
                        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                        page.wait_for_timeout(1200)
                    try:
                        page.wait_for_selector("ytd-comment-renderer, ytd-comment-view-model", timeout=8000)
                    except Exception:
                        pass
                    cs = page.evaluate(JS_EXTRACT_COMMENTS)
                except Exception as e:
                    log(f"  评论 err {v['video_id']}: {str(e)[:50]}")
                    cs = []
                for c in cs:
                    if len(c.get("text") or "") >= 3:
                        c["video_id"] = v["video_id"]
                        c["video_title"] = v["title"]
                        comments.append(c)
                if i % 5 == 0:
                    save(out, queries, videos, comments)  # 增量落盘
                    log(f"  评论 [{i}/{min(args.details, len(videos))}] 累计 {len(comments)}")
            save(out, queries, videos, comments)  # 评论落盘
            log(f"✓ 评论已落盘 {len(comments)} 条")

            # ---- 阶段3：缩略图并发下载（不阻塞主数据）----
            def dl_thumb(v):
                if not v.get("thumb"):
                    return None
                path = img_dir / f"YT_{v['video_id']}.jpg"
                v["thumb_file"] = str(path)
                if path.exists() and path.stat().st_size > 500:
                    return None
                try:
                    resp = context.request.get(v["thumb"], timeout=10000)
                    if resp.ok:
                        path.write_bytes(resp.body())
                except Exception:
                    pass
                return None

            with ThreadPoolExecutor(max_workers=8) as ex:
                list(ex.map(dl_thumb, videos))
            save(out, queries, videos, comments)  # 最终写回 thumb_file
            log(f"✓ 缩略图完成，最终写盘 {len(videos)} 视频 + {len(comments)} 评论")
            context.close()
            browser.close()
    except Exception as e:
        log(f"[WARN] 异常：{str(e)[:100]}，已抓数据已尽量落盘")
        save(out, queries, videos, comments)
    return 0


if __name__ == "__main__":
    sys.exit(main())
