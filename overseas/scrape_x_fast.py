#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""【已停用 / DEPRECATED】本脚本依赖账号 cookie，2026-12-12 已导致账号风控。
请勿再使用。改用 scrape_x_safe.py（免登录、低频率的 Nitter / snscrape 方案）。

X 采集（优化版）：多检索式搜索 + 数据先落盘 + 媒体并发下载。

优化点（解决串行下载媒体导致超时丢数据）：
1) 搜索完立即写 x_multi.json（tweets 数据先落盘）；
2) 媒体用 ThreadPoolExecutor 并发下载（12 线程），单张限时；
3) 媒体下载失败不影响主数据；最后再写一次回带 file_path。

复用 playwright_scrape_v2 的解析函数。
用法：export X_COOKIE="..."; python scrape_x_fast.py --queries-file q.txt --max 400 --out out.json
"""
import os, sys, json, time, argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

HERE = Path(os.path.dirname(os.path.abspath(__file__)))


def log(*a):
    print(f"[{datetime.now():%H:%M:%S}]", *a, flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--queries-file", required=True)
    ap.add_argument("--max", type=int, default=400)
    ap.add_argument("--scrolls", type=int, default=16)
    ap.add_argument("--proxy", default=os.environ.get("VIDEO_PROXY", "http://127.0.0.1:7890").strip(),
                    help="代理地址；不需要代理时传 --proxy ''")
    ap.add_argument("--out", required=True)
    ap.add_argument("--media-root", default=None)
    ap.add_argument("--skip-media", action="store_true")
    ap.add_argument("--browser", default=os.environ.get("X_BROWSER", "chrome"),
                    help="Playwright 浏览器通道：chrome / msedge")
    ap.add_argument("--headed", action="store_true",
                    help="有界面模式；X 搜索在无头模式下返回空，需有界面 Chrome")
    args = ap.parse_args()

    sys.path.insert(0, str(HERE))
    from playwright_scrape_v2 import parse_cookie, walk_tweets
    from playwright.sync_api import sync_playwright

    queries = [q.strip() for q in Path(args.queries_file).read_text(encoding="utf-8").splitlines()
               if q.strip() and not q.startswith("#")]
    root = Path(args.media_root or Path(args.out).parent.parent.parent)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cookie_raw = os.environ.get("X_COOKIE", "")
    if "auth_token=" not in cookie_raw:
        log("ERROR: 请先设置 X_COOKIE")
        sys.exit(1)

    captured = []
    tweets = []
    launch_kw = {"proxy": {"server": args.proxy}} if args.proxy else {}
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel=args.browser, headless=not args.headed, **launch_kw)
            context = browser.new_context(
                viewport={"width": 1400, "height": 900}, locale="en-US",
                user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"))
            context.add_cookies(parse_cookie(cookie_raw))
            page = context.new_page()

            def on_response(resp):
                if "/i/api/graphql/" in resp.url and "SearchTimeline" in resp.url and resp.status == 200:
                    try:
                        captured.append(resp.json())
                    except Exception:
                        pass
            page.on("response", on_response)

            for qi, q in enumerate(queries, 1):
                before = len(captured)
                url = "https://x.com/search?q=" + quote(q) + "&src=typed_query&f=live"
                log(f"[{qi}/{len(queries)}] {q}")
                for attempt in range(2):
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=50000)
                        break
                    except Exception as e:
                        log(f"  goto retry {attempt}: {str(e)[:50]}")
                page.wait_for_timeout(4000)
                idle = 0
                for s in range(args.scrolls):
                    b = len(captured)
                    page.mouse.wheel(0, 3500)
                    page.wait_for_timeout(1500)
                    idle = idle + 1 if len(captured) == b else 0
                    if idle >= 5:
                        break
                log(f"  +{len(captured) - before} 响应（累计 {len(captured)}）")
            # 原始响应落盘（便于恢复）
            try:
                out.with_name(out.stem + "_raw.json").write_text(
                    json.dumps({"search": captured}, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass

            seen = set()
            for data in captured:
                for t in walk_tweets(data):
                    if t["id"] in seen or t.get("parent_id"):
                        continue
                    seen.add(t["id"])
                    t["query_hit"] = True
                    tweets.append(t)
                    if len(tweets) >= args.max:
                        break
                if len(tweets) >= args.max:
                    break

            # 数据先落盘
            result = {"query": queries, "scraped_at": datetime.now().isoformat(),
                      "method": "playwright real Edge multi-query (fast)",
                      "count": len(tweets), "tweets": tweets, "replies": []}
            out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            log(f"✓ 数据先落盘 {len(tweets)} 条 -> {out}")

            # 媒体并发下载
            if not args.skip_media:
                img_dir, vid_dir = root / "media" / "images", root / "media" / "videos"
                img_dir.mkdir(parents=True, exist_ok=True)
                vid_dir.mkdir(parents=True, exist_ok=True)

                def dl_image(im):
                    url = im["source_url"]
                    ext = ".png" if "format=png" in url else ".jpg"
                    path = img_dir / f"{im['image_id']}{ext}"
                    if path.exists() and path.stat().st_size > 500:
                        im["file_path"] = str(path); return
                    try:
                        resp = context.request.get(url + "?format=png&name=4096x4096", timeout=12000)
                        if resp.ok:
                            path.write_bytes(resp.body())
                            im["file_path"] = str(path)
                    except Exception:
                        pass

                def dl_video(v):
                    url = v["source_url"]
                    path = vid_dir / f"{v['video_id']}.mp4"
                    if path.exists() and path.stat().st_size > 500:
                        v["file_path"] = str(path); return
                    try:
                        resp = context.request.get(url, timeout=25000)
                        if resp.ok:
                            path.write_bytes(resp.body())
                            v["file_path"] = str(path)
                    except Exception:
                        pass

                imgs = [im for t in tweets for im in t.get("images", [])]
                vids = [v for t in tweets for v in t.get("videos", [])]
                log(f"媒体并发下载：{len(imgs)} 图 + {len(vids)} 视频")
                with ThreadPoolExecutor(max_workers=12) as ex:
                    list(ex.map(dl_image, imgs))
                with ThreadPoolExecutor(max_workers=8) as ex:
                    list(ex.map(dl_video, vids))
                out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
                ok_img = sum(1 for im in imgs if im.get("file_path"))
                ok_vid = sum(1 for v in vids if v.get("file_path"))
                log(f"✓ 媒体完成：{ok_img}/{len(imgs)} 图 + {ok_vid}/{len(vids)} 视频，已回写")
            context.close()
            browser.close()
    except Exception as e:
        log(f"[WARN] 异常：{str(e)[:100]}，数据已尽量落盘")
        try:
            out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
