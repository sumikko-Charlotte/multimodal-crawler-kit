#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视频自动下载统一配置（国外平台）。

设计目标：一次配置登录态与网络，之后批量自动下载，无需逐条人工干预。
所有可变项都可以用环境变量覆盖，不需要改代码。
"""
import os
import shutil
import sys

# ---- 工作区根目录（crawler_kit/）----
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---- 代理 ----
# 访问 YouTube / X 需要代理。默认 127.0.0.1:7890（Clash 等工具的常用端口）。
# 端口不同或不需要代理时，设置环境变量 VIDEO_PROXY，例如：
#   PowerShell:  $env:VIDEO_PROXY="http://127.0.0.1:10809"     # 换端口
#   PowerShell:  $env:VIDEO_PROXY=""                            # 不使用代理
PROXY = os.environ.get("VIDEO_PROXY", "http://127.0.0.1:7890").strip()

# ---- yt-dlp：优先用 PATH 里的可执行文件，找不到则用当前 Python 环境的模块 ----
def find_ytdlp():
    exe = shutil.which("yt-dlp")
    return [exe] if exe else [sys.executable, "-m", "yt_dlp"]

YTDLP = find_ytdlp()


# ---- ffmpeg：用于音视频合并，PATH 里没有则用 imageio-ffmpeg 自带的 ----
def find_ffmpeg():
    p = shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


FFMPEG = find_ffmpeg()

# ---- 数据目录（相对于本文件所在的 crawler_kit/）----
RAW_DIR = os.path.join(ROOT, "raw")
CLEANED_DIR = os.path.join(ROOT, "cleaned")
ANNOTATED_DIR = os.path.join(ROOT, "annotated")
MEDIA_DIR = os.path.join(RAW_DIR, "media")

# ---- 下载去重台账：已下载的视频 ID 不再重复下载 ----
ARCHIVE_FILE = os.path.join(RAW_DIR, "downloaded.txt")

# ---- 浏览器登录态 ----
# 实测结论：YouTube 与 X 的公开视频都不需要登录态。默认不读取浏览器 cookie。
# 如确有必要，可设环境变量 COOKIES_BROWSER=edge 后自行在命令中加 --cookies-from-browser。
COOKIES_FROM_BROWSER = os.environ.get("COOKIES_BROWSER") or None

# ---- 下载清晰度策略 ----
# 数据集用途建议 720p 以内，兼顾画质与体积；可用环境变量 VIDEO_FORMAT 改为 "best" / "worst"
FORMAT = os.environ.get("VIDEO_FORMAT", "bv*[height<=720]+ba/b[height<=720]/best")

# ---- 平台专属格式：X 用轻格式避免 HLS 多分片（代理下 60 分片会严重拖慢/超时）----
PLATFORM_FORMAT = {
    # 实测：worst[ext=mp4]/worst 对 X 单文件约 2MB，很快；默认 bv*+ba 会选 60 分片 m3u8
    "x": os.environ.get("X_VIDEO_FORMAT", "worst[ext=mp4]/worst/best"),
    "youtube": FORMAT,
}

# ---- 网络重试 ----
RETRIES = 5

# ---- 平台说明 ----
PLATFORMS = {
    "youtube": "yt-dlp 原生支持，公开视频无需登录；实测通过",
    "x": "yt-dlp 原生支持，公开视频无需登录；实测通过（单条下载稳定，批量需限量）",
    "weibo": "批量采集请用 domestic/ 下的 MediaCrawler 方案",
    "xhs": "yt-dlp 不支持；请用 domestic/ 下的 MediaCrawler 方案",
}
