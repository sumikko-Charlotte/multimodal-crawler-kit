#!/usr/bin/env python3
"""
v2 抓取脚本：在真实 Edge 里抓 X 搜索结果 + 评论链 + 图片/视频。

相比 v1 的修正：
- 保留 media 元数据（legacy.extended_entities.media），不再丢弃图片/视频；
- 新增 --with-replies N：对前 N 条原帖打开详情页，抓评论/评论的回复并记录 parent_id；
- 下载图片/视频到 media/images、media/videos；
- 视频不做内容标注，只保留 video_id + 路径 + 源 URL。

用法（需先设置环境变量 X_COOKIE，格式见 README）：
  python playwright_scrape_v2.py --query "Waymo school bus lang:en" --max 100 --with-replies 10 --out <事件目录>/raw/x_scraped/x_single.json

说明：本文件同时被 scrape_x_fast.py 引用（parse_cookie / walk_tweets 等解析函数），
多检索式批量采集请直接用 scrape_x_fast.py。
"""
import os, sys, json, re, time, argparse, hashlib
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

HERE = Path(os.path.dirname(os.path.abspath(__file__)))
ROOT = HERE.parent


def log(*a):
    print(f"[{datetime.now():%H:%M:%S}]", *a, flush=True)


def parse_cookie(raw):
    cookies = []
    for part in raw.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, value = part.split("=", 1)
        cookies.append({"name": name.strip(), "value": value.strip(),
                        "domain": ".x.com", "path": "/"})
    return cookies


def unwrap_result(r):
    """兼容 TweetWithVisibilityResults 包装。"""
    if not isinstance(r, dict):
        return None
    if r.get("__typename") == "TweetWithVisibilityResults" and isinstance(r.get("tweet"), dict):
        return r["tweet"]
    return r


def extract_tweet(obj, fallback_parent=None):
    """从任意 GraphQL 子树里抽出一条推/评：{id, author, text, media, parent_id...}"""
    if not isinstance(obj, dict):
        return None
    if "tweet_results" in obj:
        obj = obj["tweet_results"]
    if "result" in obj and isinstance(obj["result"], dict):
        obj = obj["result"]
    r = unwrap_result(obj)
    if not r or not r.get("rest_id") or not isinstance(r.get("legacy"), dict):
        return None
    legacy = r["legacy"]
    text = legacy.get("full_text")
    if not text:
        full = (r.get("note_tweet", {}).get("note_tweet_results", {})
                .get("result", {}))
        text = full.get("text") or ""
    if not text:
        return None
    user = ((r.get("core", {}).get("user_results", {}).get("result", {}) or {})
            .get("core") or (r.get("core", {}).get("user_results", {}).get("result", {}) or {})
            .get("legacy") or {})
    screen_name = user.get("screen_name")
    medias = (legacy.get("extended_entities", {}).get("media")
              or legacy.get("entities", {}).get("media") or [])
    images, videos = [], []
    for m in medias:
        if m.get("video_info") or m.get("type") in ("video", "animated_gif"):
            variants = (m.get("video_info") or {}).get("variants") or []
            mp4 = [v for v in variants if v.get("content_type") == "video/mp4" and v.get("url")]
            url = (max(mp4, key=lambda v: v.get("bitrate") or 0)["url"]
                   if mp4 else m.get("media_url_https"))
            videos.append({"video_id": str(m.get("id_str") or m.get("id") or hashlib.md5(
                str(url).encode()).hexdigest()[:10]), "source_url": url})
        else:
            url = m.get("media_url_https")
            if url:
                images.append({"image_id": str(m.get("id_str") or m.get("id") or hashlib.md5(
                    url.encode()).hexdigest()[:10]), "source_url": url})
    parent = str(legacy.get("in_reply_to_status_id_str") or fallback_parent or "") or None
    if parent == str(r["rest_id"]):
        parent = None   # entryId 的 tweet-<id> 是自身，不是父帖
    return {
        "id": str(r["rest_id"]),
        "created_at": legacy.get("created_at"),
        "author": screen_name,
        "author_name": user.get("name"),
        "text": text,
        "lang": legacy.get("lang"),
        "favorite_count": legacy.get("favorite_count"),
        "retweet_count": legacy.get("retweet_count"),
        "reply_count": legacy.get("reply_count"),
        "url": f"https://x.com/{screen_name}/status/{r['rest_id']}" if screen_name else None,
        "parent_id": parent,
        "images": images,
        "videos": videos,
    }


def walk_tweets(node, parent=None):
    """递归遍历 GraphQL 响应，产出所有推文/评论（用于 TweetDetail 评论链）。"""
    if isinstance(node, dict):
        entry_id = node.get("entryId", "")
        fallback = None
        m = re.search(r"tweet-(\d+)", entry_id)
        if m:
            fallback = m.group(1)
        if "tweet_results" in node:
            t = extract_tweet(node, parent or fallback)
            if t:
                yield t
        for k, v in node.items():
            yield from walk_tweets(v, parent or fallback)
    elif isinstance(node, list):
        for item in node:
            yield from walk_tweets(item, parent)


def download_media(context, tweets, media_root):
    """用浏览器上下文下载图片/视频（带登录态）。"""
    img_dir, vid_dir = media_root / "images", media_root / "videos"
    img_dir.mkdir(parents=True, exist_ok=True)
    vid_dir.mkdir(parents=True, exist_ok=True)
    for t in tweets:
        for im in t.get("images", []):
            url = im["source_url"]
            ext = ".png" if "format=png" in url else ".jpg"
            path = img_dir / f"{im['image_id']}{ext}"
            if not path.exists():
                try:
                    resp = context.request.get(url + "?format=png&name=4096x4096", timeout=30000)
                    if resp.ok:
                        path.write_bytes(resp.body())
                        im["file_path"] = str(path)
                        log(f"  img <- {im['image_id']}")
                except Exception as e:
                    log(f"  img failed {im['image_id']}: {e}")
            else:
                im["file_path"] = str(path)
        for v in t.get("videos", []):
            url = v["source_url"]
            path = vid_dir / f"{v['video_id']}.mp4"
            if not path.exists():
                try:
                    resp = context.request.get(url, timeout=60000)
                    if resp.ok:
                        path.write_bytes(resp.body())
                        v["file_path"] = str(path)
                        log(f"  vid <- {v['video_id']}")
                except Exception as e:
                    log(f"  vid failed {v['video_id']}: {e}")
            else:
                v["file_path"] = str(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--query", required=True, help='X 高级检索式，例如 "Waymo school bus lang:en"')
    ap.add_argument("--max", type=int, default=100)
    ap.add_argument("--with-replies", type=int, default=0, help="抓前 N 条原帖的评论")
    ap.add_argument("--proxy", default=os.environ.get("VIDEO_PROXY", "http://127.0.0.1:7890").strip(),
                    help="代理地址；不需要代理时传 --proxy ''")
    ap.add_argument("--out", default=None)
    ap.add_argument("--media-root", default=None, help="图片/视频保存目录，默认 <kit>/media")
    ap.add_argument("--headed", action="store_true", help="显示浏览器窗口")
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    cookie_raw = os.environ.get("X_COOKIE", "")
    if not cookie_raw or "auth_token=" not in cookie_raw:
        log("ERROR: 请先设置 X_COOKIE")
        sys.exit(1)
    cookies = parse_cookie(cookie_raw)
    out = Path(args.out or ROOT / "raw" / "x_scraped" /
               f"x_search_v2_{datetime.now():%Y%m%d_%H%M%S}.json")
    out.parent.mkdir(parents=True, exist_ok=True)

    captured_search, captured_detail = [], []

    with sync_playwright() as p:
        log("启动真实 Edge…")
        kw = dict(channel="msedge", headless=not args.headed)
        if args.proxy:
            kw["proxy"] = {"server": args.proxy}
        browser = p.chromium.launch(**kw)
        context = browser.new_context(
            viewport={"width": 1400, "height": 900}, locale="en-US",
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"))
        context.add_cookies(cookies)
        page = context.new_page()

        def on_response(resp):
            url = resp.url
            if "/i/api/graphql/" in url:
                log(f"  API {resp.status} {url.split('/')[-1].split('?')[0]}")
            if "/i/api/graphql/" not in url or resp.status != 200:
                return
            try:
                data = resp.json()
            except Exception:
                return
            if "SearchTimeline" in url:
                captured_search.append(data)
                log("  + SearchTimeline")
            elif "TweetDetail" in url:
                captured_detail.append(data)
                log("  + TweetDetail")

        page.on("response", on_response)

        search_url = "https://x.com/search?q=" + quote(args.query) + "&src=typed_query&f=live"
        log(f"打开搜索页：{search_url}")
        try:
            page.goto(search_url, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            log(f"goto 警告：{e}")
        try:
            log(f"页面 URL：{page.url} | title：{page.title()}")
            log("页面文本片段：" + (page.locator("body").inner_text(timeout=5000) or "")[:160].replace("\n", " "))
            page.screenshot(path=str(out.with_suffix(".png")), full_page=False)
        except Exception as e:
            log(f"诊断信息获取失败：{e}")
        deadline = time.time() + 40
        while time.time() < deadline and not captured_search:
            page.wait_for_timeout(1000)

        idle = 0
        for _ in range(40):
            before = len(captured_search)
            page.mouse.wheel(0, 3000)
            page.wait_for_timeout(1500)
            idle = idle + 1 if len(captured_search) == before else 0
            if idle >= 5 or len(captured_search) * 20 >= args.max:
                break

        tweets = []
        seen = set()
        for data in captured_search:
            for t in walk_tweets(data):
                if t["id"] in seen or t.get("parent_id"):
                    continue
                seen.add(t["id"])
                tweets.append(t)
                if len(tweets) >= args.max:
                    break
            if len(tweets) >= args.max:
                break
        log(f"搜索抓到 {len(tweets)} 条原帖")

        replies = []
        if args.with_replies:
            for t in tweets[: args.with_replies]:
                if not t.get("url"):
                    continue
                before = len(captured_detail)
                try:
                    page.goto(t["url"], wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_timeout(6000)
                except Exception as e:
                    log(f"打开详情失败 {t['id']}: {e}")
                    continue
                if len(captured_detail) == before:
                    page.wait_for_timeout(4000)
                for data in captured_detail[before:]:
                    for r in walk_tweets(data):
                        if r["id"] == t["id"] or not r.get("parent_id"):
                            continue
                        r["context_text"] = t["text"][:280]
                        replies.append(r)
                log(f"  {t['id']} 评论累计 {len(replies)}")
                if len(replies) >= 100:
                    break

        all_tweets = tweets + replies
        download_media(context, all_tweets, Path(args.media_root) if args.media_root else ROOT / "media")

        raw_dump = out.with_name(out.stem + "_raw.json")
        raw_dump.write_text(json.dumps({"search": captured_search, "details": captured_detail},
                                       ensure_ascii=False), encoding="utf-8")
        log(f"原始响应备份：{raw_dump}")
        context.close()
        browser.close()

    result = {
        "query": args.query,
        "scraped_at": datetime.now().isoformat(),
        "method": "playwright + real Edge v2 (media + replies)",
        "count": len(tweets),
        "reply_count": len(replies),
        "tweets": tweets,
        "replies": replies,
    }
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"✓ 保存 {len(tweets)} 条帖子 + {len(replies)} 条评论 -> {out}")


if __name__ == "__main__":
    main()
