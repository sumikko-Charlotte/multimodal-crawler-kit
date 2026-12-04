#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把一个补充 YouTube 采集 JSON 合并进主文件，按 video_id / 评论文本去重。

用法：python merge_youtube.py --main raw/youtube/youtube.json --extra raw/youtube/youtube_more.json
"""
import os, json, argparse
from datetime import datetime


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--main", required=True)
    ap.add_argument("--extra", required=True)
    args = ap.parse_args()
    m = json.load(open(args.main, encoding="utf-8"))
    e = json.load(open(args.extra, encoding="utf-8"))

    vids = {v["video_id"]: v for v in m.get("videos", [])}
    for v in e.get("videos", []):
        if v["video_id"] not in vids:
            vids[v["video_id"]] = v
    ckeys = set((c.get("video_id", ""), c.get("text", "")) for c in m.get("comments", []))
    comments = list(m.get("comments", []))
    for c in e.get("comments", []):
        k = (c.get("video_id", ""), c.get("text", ""))
        if k not in ckeys:
            comments.append(c)
            ckeys.add(k)
    m["videos"] = list(vids.values())
    m["comments"] = comments
    m["count"] = len(m["videos"])
    m["comment_count"] = len(comments)
    m["merged_at"] = datetime.now().isoformat()
    json.dump(m, open(args.main, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"合并完成：{len(m['videos'])} 视频，{len(comments)} 评论")


if __name__ == "__main__":
    main()
