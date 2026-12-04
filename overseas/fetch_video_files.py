#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从事件采集数据里提取 YouTube/X 视频链接，下载真实视频文件并回填 file_path。

用途：让交付数据的 videos[] 字段指向真实落盘的视频文件（视频/图片/文字齐全）。
YouTube 用 yt-dlp 直连免登录；每个事件限量下载（默认 25 条），控制体积并避免触发反爬。
X 的图片/视频在 scrape_x_fast.py 阶段已并发下载，这里只处理 YouTube 视频文件。

用法：
  python fetch_video_files.py --event-dir <事件目录> --limit 25
"""
import os, sys, json, argparse, subprocess, glob
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config


def log(*a):
    print(f"[{datetime.now():%H:%M:%S}]", *a, flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--event-dir", required=True)
    ap.add_argument("--limit", type=int, default=25, help="最多下载多少个真实视频文件")
    ap.add_argument("--format", default="worst[ext=mp4]/worst/best")
    args = ap.parse_args()

    root = os.path.abspath(args.event_dir)
    yt_json = os.path.join(root, "raw", "youtube", "youtube.json")
    if not os.path.exists(yt_json):
        log(f"[FAIL] 无 YouTube 采集文件：{yt_json}")
        return 1
    yd = json.load(open(yt_json, encoding="utf-8"))
    videos = yd.get("videos", [])
    if not videos:
        log("[FAIL] YouTube 数据里没有视频")
        return 1

    vid_dir = os.path.join(root, "media", "videos", "youtube")
    os.makedirs(vid_dir, exist_ok=True)
    archive = os.path.join(root, "raw", "video_downloaded.txt")

    downloaded = 0
    for v in videos[:args.limit]:
        vid = v["video_id"]
        url = v.get("url") or f"https://www.youtube.com/watch?v={vid}"
        out_tpl = os.path.join(vid_dir, f"{vid}.%(ext)s")
        cmd = list(config.YTDLP)
        if config.PROXY:
            cmd += ["--proxy", config.PROXY]
        cmd += ["--no-warnings", "--no-playlist",
                "--retries", "3", "-f", args.format,
                "--download-archive", archive, "-o", out_tpl, url]
        if config.FFMPEG:
            cmd += ["--ffmpeg-location", config.FFMPEG]
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="ignore", timeout=120)
        files = [p for p in glob.glob(os.path.join(vid_dir, vid + ".*"))
                 if not p.lower().endswith((".json", ".webp", ".jpg", ".png", ".part"))]
        if files:
            v["video_file"] = os.path.relpath(files[0], root).replace("\\", "/")
            downloaded += 1
            log(f"  OK {vid} -> {os.path.basename(files[0])}")
        else:
            v["video_file"] = ""
            log(f"  FAIL {vid}: {(proc.stderr or '')[:80]}")

    # 回填采集 JSON
    json.dump(yd, open(yt_json, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    log(f"✓ 下载 {downloaded}/{min(args.limit, len(videos))} 个真实视频文件，已回填 video_file")
    return 0


if __name__ == "__main__":
    sys.exit(main())
