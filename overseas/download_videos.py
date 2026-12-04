#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视频自动下载器（统一调度 + 平台适配器 + 独立媒体下载）

用法示例：
  # 1) 下载单个 YouTube 视频（公开视频免登录）
  python download_videos.py --platform youtube --urls https://www.youtube.com/watch?v=xxxx

  # 2) 从 URL 列表批量下载（每行一个链接）
  python download_videos.py --platform youtube --url-file urls.txt

  # 3) X 的视频文件（公开视频免登录；批量下载建议限量，每事件 20~25 条）
  python download_videos.py --platform x --url-file x_urls.txt

  # 4) 小红书 / 微博：本脚本会提示改用 domestic/ 下的 MediaCrawler 方案

设计要点：
  - 登录态：YouTube 与 X 的公开视频实测均不需要 cookie；
  - 断点续传：--download-archive 记录已下载 ID，重复运行不重复下载；
  - 下载后生成 info.json 与统一字段清单（raw/video_meta_<平台>.json），
    含 media_id、时长、分辨率、哈希、下载状态等。
"""
import os, sys, json, hashlib, argparse, subprocess, glob
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config


def log(*a):
    print(f"[{datetime.now():%H:%M:%S}]", *a, flush=True)


def read_urls(args):
    urls = []
    if args.urls:
        urls.extend([u.strip() for u in args.urls if u.strip()])
    if args.url_file:
        with open(args.url_file, encoding="utf-8") as f:
            urls.extend([ln.strip() for ln in f if ln.strip() and not ln.startswith("#")])
    # 去重保序
    seen, out = set(), []
    for u in urls:
        if u not in seen:
            seen.add(u); out.append(u)
    return out


def build_cmd(url, platform, outdir, cookies_file=None):
    """按平台组装 yt-dlp 命令。

    实测结论（2026-12-04）：
      - YouTube 公开视频：无需 cookie，直连即可；
      - X：yt-dlp 用 guest token 即可下载公开视频，无需 cookie（已用真实事件视频验证通过）；
      - 微博：需要登录态，优先用 --cookies-file（Netscape 格式），避免
              --cookies-from-browser 在 Edge 运行时触发数据库锁（yt-dlp issue 7271）。
    """
    cmd = list(config.YTDLP)
    if config.PROXY:
        cmd += ["--proxy", config.PROXY]
    cmd += ["--no-warnings", "--no-playlist", "--retries", str(config.RETRIES)]
    # 登录态：仅当显式提供 cookie 文件时才注入（X/YouTube 无需）
    if cookies_file and os.path.exists(cookies_file):
        cmd += ["--cookies", cookies_file]
    if config.FFMPEG:
        cmd += ["--ffmpeg-location", config.FFMPEG]
    fmt = getattr(config, "PLATFORM_FORMAT", {}).get(platform, config.FORMAT)
    cmd += ["-f", fmt]
    cmd += ["--write-info-json", "--write-thumbnail", "--write-description"]
    cmd += ["--download-archive", config.ARCHIVE_FILE]
    cmd += ["-o", os.path.join(outdir, f"{platform}_%(id)s", "%(id)s.%(ext)s")]
    cmd += [url]
    return cmd


def file_sha256(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return ""


def build_metadata(platform, info_file, media_dir):
    """把 yt-dlp 的 info.json 转成项目统一的视频字段。

    字段对齐两处权威来源：
      - 飞书《多模态内容生成——数据集构建方案》：
        source.type / source.platform / source.url / source.published_at /
        source.collected_at / content.videos[].video_id / content.videos[].file_path /
        media_labels.videos[]（与图片共用标注规则）；
      - 老师视频爬取任务的新增采集字段：media_id、时长、分辨率、音轨、
        哈希、下载状态、工具版本、失败原因等。
    """
    try:
        info = json.load(open(info_file, encoding="utf-8"))
    except Exception:
        return None
    raw_videos = glob.glob(os.path.join(media_dir, "*.*"))
    raw_videos = [v for v in raw_videos
                  if not v.lower().endswith((".json", ".jpg", ".png", ".webp", ".description"))]
    main_video = raw_videos[0] if raw_videos else ""
    # 缩略图：yt-dlp 生成的名字是 <id>.webp/.jpg，不是 thumb.*
    thumb = ""
    for ext in (".webp", ".jpg", ".png"):
        cands = [p for p in glob.glob(os.path.join(media_dir, "*" + ext))
                 if os.path.basename(p) not in [os.path.basename(raw_video) for raw_video in raw_videos]]
        if cands:
            thumb = cands[0]; break

    vid_id = info.get("id", "")
    uploaded = info.get("upload_date", "")
    published = None
    if uploaded and len(uploaded) == 8:
        published = f"{uploaded[:4]}-{uploaded[4:6]}-{uploaded[6:]}"

    def rel(p):
        return os.path.relpath(p, config.ROOT).replace("\\", "/") if p else ""

    has_audio = bool(info.get("acodec") and info.get("acodec") != "none")
    record = {
        # ---- 身份 / 来源（飞书规范第一部分）----
        "record_id": f"V_{platform.upper()}_{vid_id}",
        "source": {
            "type": "video",
            "platform": platform,
            "url": info.get("webpage_url") or info.get("url"),
            "published_at": published,
            "collected_at": datetime.now().astimezone().isoformat(),
            "record_kind": "real_collected",
        },
        # ---- 平台原生字段（老师新增要求）----
        "platform": platform,
        "native_post_id": info.get("id"),
        "native_video_id": vid_id,
        "source_url": info.get("webpage_url") or info.get("url"),
        "title": info.get("title"),
        "author": info.get("uploader") or info.get("channel"),
        "description": (info.get("description") or "")[:2000],
        "duration_sec": info.get("duration"),
        "width": info.get("width"),
        "height": info.get("height"),
        # ---- 媒体资产登记（飞书规范 content.videos[]）----
        "content": {
            "text": (info.get("description") or "")[:2000] or None,
            "images": [{"image_id": f"IMG_V_{vid_id}", "file_path": rel(thumb)}] if thumb else [],
            "videos": [{
                "video_id": f"VID_{vid_id}",
                "file_path": rel(main_video) if main_video else "",
            }],
            "parent_record_id": None,
        },
        # ---- 下载技术字段（老师新增要求）----
        "media": {
            "media_id": f"VID_{vid_id}",
            "video_path": rel(main_video),
            "thumbnail_path": rel(thumb),
            "format_id": info.get("format_id"),
            "ext": info.get("ext"),
            "file_size_bytes": os.path.getsize(main_video) if main_video else 0,
            "sha256": file_sha256(main_video) if main_video else "",
            "width": info.get("width"),
            "height": info.get("height"),
            "duration_sec": info.get("duration"),
            "has_audio": has_audio,
            "fps": info.get("fps"),
            "download_status": "success" if main_video else "failed",
            "failure_reason": "" if main_video else "no media file produced",
            "tool": f"yt-dlp {_ytdlp_version()}",
        },
        # ---- 标注占位（飞书规范 media_labels.videos[]，待标注）----
        "content_labels": {"summary": None, "primary_function": None},
        "annotations": [],
        "media_labels": {"images": [], "videos": []},
        "annotation_meta": {"stage": "raw", "note": "原始版；待清洗与标注"},
        "version": "raw",
    }
    return record


def _ytdlp_version():
    try:
        import yt_dlp
        return yt_dlp.version.__version__
    except Exception:
        return "unknown"


def download_one(url, platform, cookies_file=None):
    vid_dir = os.path.join(config.MEDIA_DIR, platform)
    os.makedirs(vid_dir, exist_ok=True)
    cmd = build_cmd(url, platform, vid_dir, cookies_file=cookies_file)
    log(f"[{platform}] 下载: {url}")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    tail = (proc.stdout or proc.stderr or "").strip().splitlines()[-3:]
    for line in tail:
        log("   ", line[:160])
    if proc.returncode != 0:
        log(f"[FAIL] 下载失败: {url}")
        return None
    return vid_dir


def finalize_metadata(platform):
    """扫描本次下载的 info.json，生成统一元数据清单。"""
    pattern = os.path.join(config.MEDIA_DIR, platform, "*", "*.info.json")
    rows = []
    for info_file in glob.glob(pattern):
        media_dir = os.path.dirname(info_file)
        meta = build_metadata(platform, info_file, media_dir)
        if meta:
            rows.append(meta)
    if not rows:
        return
    out = os.path.join(config.RAW_DIR, f"video_meta_{platform}.json")
    json.dump({"platform": platform, "generated_at": datetime.now().isoformat(),
               "records": rows}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    log(f"[OK] 元数据清单: {out}（{len(rows)} 条）")


def main():
    ap = argparse.ArgumentParser(description="视频自动下载器")
    ap.add_argument("--platform", required=True, choices=["youtube", "x", "weibo", "xhs"])
    ap.add_argument("--urls", nargs="*", help="一个或多个视频链接")
    ap.add_argument("--url-file", help="URL 列表文件（每行一个）")
    ap.add_argument("--cookies-file", help="Netscape 格式 cookie 文件（微博等需登录的平台用；X/YouTube 无需）")
    args = ap.parse_args()

    if args.platform in ("xhs", "weibo"):
        log(f"[提示] {args.platform} 的批量采集请用 domestic/ 目录下的 run_mediacrawler.bat（MediaCrawler，CDP 连接已登录的 Edge）")
        log("  国内平台的帖子、评论、图片、视频会一并采集，见 README「国内平台」一节。")

    urls = read_urls(args)
    if not urls:
        log("[FAIL] 未提供任何 URL。用 --urls 或 --url-file 指定。")
        return 1

    for d in (config.RAW_DIR, config.CLEANED_DIR, config.ANNOTATED_DIR, config.MEDIA_DIR):
        os.makedirs(d, exist_ok=True)

    log(f"平台={args.platform} 共 {len(urls)} 个链接，代理={config.PROXY}"
        + (f"，cookies={args.cookies_file}" if args.cookies_file else "（免登录）"))
    for u in urls:
        download_one(u, args.platform, cookies_file=args.cookies_file)
    finalize_metadata(args.platform)
    log("完成。原始数据见 raw/media/，元数据见 raw/video_meta_*.json")
    return 0

if __name__ == "__main__":
    sys.exit(main())
