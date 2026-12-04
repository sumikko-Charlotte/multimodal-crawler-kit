#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立下载 YouTube 缩略图（用 urllib + 代理，稳定可靠）。

从事件 raw/youtube/*.json 读取 video_id + thumb URL，下载到 media/images/YT_<id>.jpg。
用法：python fetch_thumbs.py --event-dir <事件目录>
"""
import os, json, glob, argparse, urllib.request
from concurrent.futures import ThreadPoolExecutor


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--event-dir", required=True)
    ap.add_argument("--proxy", default=os.environ.get("VIDEO_PROXY", "http://127.0.0.1:7890").strip(),
                    help="代理地址；不需要代理时传 --proxy ''")
    args = ap.parse_args()
    root = os.path.abspath(args.event_dir)
    img_dir = os.path.join(root, "media", "images")
    os.makedirs(img_dir, exist_ok=True)

    # 收集所有 (video_id, thumb_url)
    items = {}
    for jf in glob.glob(os.path.join(root, "raw", "youtube", "*.json")):
        if jf.endswith("_raw.json"):
            continue
        try:
            d = json.load(open(jf, encoding="utf-8"))
        except Exception:
            continue
        for v in d.get("videos", []):
            vid = v.get("video_id")
            url = v.get("thumb") or (f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg" if vid else "")
            if vid and url:
                items[vid] = url

    if args.proxy:
        op = urllib.request.build_opener(urllib.request.ProxyHandler(
            {"http": args.proxy, "https": args.proxy}))
    else:
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    op.addheaders = [("User-Agent", "Mozilla/5.0")]

    def dl(item):
        vid, url = item
        path = os.path.join(img_dir, f"YT_{vid}.jpg")
        if os.path.exists(path) and os.path.getsize(path) > 1000:
            return True
        for u in [url, f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"]:
            try:
                data = op.open(u, timeout=15).read()
                if len(data) > 1000:
                    open(path, "wb").write(data)
                    return True
            except Exception:
                pass
        return False

    with ThreadPoolExecutor(max_workers=16) as ex:
        results = list(ex.map(dl, items.items()))
    ok = sum(1 for r in results if r)
    print(f"缩略图下载：{ok}/{len(items)} 成功 -> {img_dir}")


if __name__ == "__main__":
    main()
