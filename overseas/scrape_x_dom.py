#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""【已停用 / DEPRECATED】本脚本依赖账号 cookie，2026-12-12 已导致账号风控。
请勿再使用。改用 scrape_x_safe.py（免登录、低频率的 Nitter / snscrape 方案）。

X 搜索采集（DOM 版，有界面 Chrome，低强度，避免触发风控）。

X 新版搜索页不再稳定触发 SearchTimeline GraphQL 响应，但结果已渲染进 DOM。
本脚本从 article 元素直接抽取帖子文本、作者、时间、配图与视频缩略图；
只跑少量检索式、少量滚动，控制总量，避免封号。

用法：
  $env:X_COOKIE=...
  python scrape_x_dom.py --queries-file q.txt --max 120 --queries 6 --scrolls 4 \
      --browser chrome --out x_raw.json --media-root <事件目录>
"""
import os
import re
import json
import argparse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlparse
from concurrent.futures import ThreadPoolExecutor

from playwright.sync_api import sync_playwright
from playwright_scrape_v2 import parse_cookie

JS_EXTRACT = r"""() => {
  const out=[];
  document.querySelectorAll('article').forEach(a=>{
    const link=[...a.querySelectorAll('a[href*="/status/"]')].find(x=>/^\/\w+\/status\/\d+/.test(x.getAttribute('href')||''));
    if(!link) return;
    const href=link.getAttribute('href');
    const id=(href.match(/\/status\/(\d+)/)||[])[1];
    if(!id) return;
    const dirs=[...a.querySelectorAll('[dir="auto"]')].map(x=>x.innerText.trim()).filter(Boolean);
    const lines=a.innerText.split('\n').map(x=>x.trim()).filter(Boolean);
    const images=[...a.querySelectorAll('img')].map(x=>x.src||'')
      .filter(x=>x.includes('pbs.twimg.com/media/'));
    const videos=[...a.querySelectorAll('img')].map(x=>x.src||'')
      .filter(x=>x.includes('ext_tw_video_thumb'));
    out.push({id, href:'https://x.com'+href.split('/analytics')[0],
      author_name:dirs[0]||lines[0]||'', text:dirs.slice(1).join(' ').slice(0,4000),
      time_text:lines.find(x=>/^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2}$|^\d+(s|m|h|d)$/.test(x))||'',
      images, videos});
  });
  return out;
}"""

MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def log(*a):
    print(f"[{datetime.now():%H:%M:%S}]", *a, flush=True)


def norm_time(s, now):
    if not s:
        return now.strftime("%Y-%m-%dT%H:%M:%SZ")
    m = re.match(r"^([A-Za-z]{3})\s+(\d{1,2})$", s)
    if m and m.group(1) in MONTHS:
        return f"2026-{MONTHS[m.group(1)]:02d}-{int(m.group(2)):02d}T00:00:00Z"
    m = re.match(r"^(\d+)(s|m|h|d)$", s)
    if m:
        unit = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}[m.group(2)]
        return (now - timedelta(**{unit: int(m.group(1))})).strftime("%Y-%m-%dT%H:%M:%SZ")
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


def as_tweet(raw, now):
    tid = raw["id"]
    author = (raw["href"].split("x.com/")[1].split("/")[0]
              if "x.com/" in raw["href"] else "")
    text = re.sub(r"\s+", " ", raw.get("text") or "").strip()
    return {
        "id": tid,
        "url": raw["href"],
        "author": author,
        "author_name": raw.get("author_name") or author,
        "created_at": norm_time(raw.get("time_text"), now),
        "text": text,
        "images": [{"image_id": f"IMG_X_{tid}_{i:04d}", "source_url": u, "file_path": ""}
                   for i, u in enumerate(raw.get("images") or [], 1)],
        "videos": [{"video_id": f"VID_X_{tid}_{i:04d}", "source_url": raw["href"], "file_path": ""}
                   for i in range(len(raw.get("videos") or []))],
        "parent_id": None,
        "context_text": None,
        "query_hit": True,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--queries-file", required=True)
    ap.add_argument("--queries", type=int, default=6, help="只用前 N 条检索式")
    ap.add_argument("--max", type=int, default=120, help="本事件最多保留多少条")
    ap.add_argument("--scrolls", type=int, default=4, help="每个检索式滚动次数")
    ap.add_argument("--browser", default="chrome")
    ap.add_argument("--proxy", default=os.environ.get("VIDEO_PROXY", "http://127.0.0.1:7890"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--media-root", required=True)
    ap.add_argument("--skip-media", action="store_true")
    args = ap.parse_args()

    cookie = os.environ.get("X_COOKIE", "")
    if "auth_token=" not in cookie:
        log("ERROR: X_COOKIE 未设置")
        return 1
    all_q = [ln.strip() for ln in Path(args.queries_file).read_text(encoding="utf-8").splitlines()
             if ln.strip() and not ln.startswith("#")]
    queries = all_q[:args.queries]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    root = Path(args.media_root)
    img_dir = root / "media" / "images"
    vid_dir = root / "media" / "videos"
    img_dir.mkdir(parents=True, exist_ok=True)
    vid_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    tweets, seen = [], set()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel=args.browser, headless=False,
                                        proxy={"server": args.proxy} if args.proxy else None)
            context = browser.new_context(viewport={"width": 1400, "height": 900}, locale="en-US")
            context.add_cookies(parse_cookie(cookie))
            page = context.new_page()
            for qi, q in enumerate(queries, 1):
                log(f"[{qi}/{len(queries)}] {q}")
                try:
                    page.goto("https://x.com/search?q=" + quote(q) + "&src=typed_query&f=top",
                              wait_until="domcontentloaded", timeout=50000)
                    page.wait_for_timeout(4500)
                    for _ in range(args.scrolls):
                        page.mouse.wheel(0, 2600)
                        page.wait_for_timeout(1300)
                    rows = page.evaluate(JS_EXTRACT)
                except Exception as e:
                    log(f"  err {str(e)[:70]}")
                    rows = []
                before = len(tweets)
                for r in rows:
                    if r["id"] in seen:
                        continue
                    seen.add(r["id"])
                    tweets.append(as_tweet(r, now))
                    if len(tweets) >= args.max:
                        break
                log(f"  +{len(tweets) - before}（累计 {len(tweets)}）")
                if len(tweets) >= args.max:
                    break

            if not args.skip_media:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler(
                    {"http": args.proxy, "https": args.proxy} if args.proxy else {}))

                def dl(im):
                    path = img_dir / f"{im['image_id']}.jpg"
                    if path.exists() and path.stat().st_size > 1000:
                        im["file_path"] = str(path)
                        return
                    url = re.sub(r"&name=\w+$", "&name=large", im["source_url"])
                    try:
                        data = opener.open(url, timeout=20).read()
                        if len(data) > 1000:
                            path.write_bytes(data)
                            im["file_path"] = str(path)
                    except Exception:
                        pass

                imgs = [im for t in tweets for im in t["images"]]
                log(f"配图 {len(imgs)} 张，开始下载")
                with ThreadPoolExecutor(max_workers=6) as ex:
                    list(ex.map(dl, imgs))
                log(f"配图成功 {sum(1 for im in imgs if im.get('file_path'))}/{len(imgs)}")
            browser.close()
    except Exception as e:
        log(f"[WARN] {str(e)[:120]}，已抓数据尽量落盘")

    result = {"query": queries, "scraped_at": now.isoformat(),
              "method": "chrome headed DOM (low intensity)",
              "count": len(tweets), "tweets": tweets, "replies": []}
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"✓ {len(tweets)} 条 -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
