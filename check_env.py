#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""环境自检：按你要采集的平台，确认工具链是否就绪。

用法：
  python check_env.py            # 检查国外平台（YouTube / X）所需环境
  python check_env.py --domestic # 同时检查国内平台（微博 / 小红书）所需的调试端口与 MediaCrawler
"""
import sys, os, socket, subprocess, importlib.util, urllib.request

DEFAULT_PROXY = "http://127.0.0.1:7890"


def main():
    domestic = "--domestic" in sys.argv
    print("=" * 62)
    print("爬虫环境自检" + ("（国外 + 国内平台）" if domestic else "（国外平台：YouTube / X）"))
    print("=" * 62)
    hard_fail, soft_warn = [], []

    # 1. Python
    v = sys.version_info
    print(f"[OK] Python {sys.version.split()[0]}  ({sys.executable})")
    if (v.major, v.minor) < (3, 10):
        hard_fail.append("Python 版本过低，请使用 3.10 及以上（实测 3.13）")

    # 2. 依赖
    for mod, pip_name, why in [
        ("playwright", "playwright", "采集 X / YouTube 页面"),
        ("yt_dlp", "yt-dlp", "下载视频文件"),
    ]:
        if importlib.util.find_spec(mod):
            print(f"[OK] {pip_name} 已安装")
        else:
            hard_fail.append(f"缺少 {pip_name}（{why}）：pip install {pip_name}")

    # 3. ffmpeg（yt-dlp 合并音视频用）
    ffmpeg = None
    try:
        import imageio_ffmpeg
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass
    if not ffmpeg:
        from shutil import which
        ffmpeg = which("ffmpeg")
    print(f"[OK] ffmpeg: {ffmpeg}" if ffmpeg
          else "[WARN] 未找到 ffmpeg：下载高清视频时无法合并音视频，可 pip install imageio-ffmpeg")
    if not ffmpeg:
        soft_warn.append("未找到 ffmpeg（只影响高清视频合并）")

    # 4. Edge 浏览器（脚本用 Playwright 驱动本机 Edge，无需另外下载浏览器）
    edge = None
    for p in (os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
              os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe")):
        if os.path.exists(p):
            edge = p
            break
    print(f"[OK] Edge: {edge}" if edge else "[FAIL] 未找到 Edge 浏览器")
    if not edge:
        hard_fail.append("未找到 Microsoft Edge，请先安装")

    # 5. 代理（访问 YouTube / X 必需）
    proxy = os.environ.get("VIDEO_PROXY", DEFAULT_PROXY).strip()
    if not proxy:
        print("[INFO] VIDEO_PROXY 为空：按「不使用代理」运行")
    else:
        try:
            op = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
            r = op.open("https://www.youtube.com", timeout=12)
            print(f"[OK] 代理 {proxy} 可访问 YouTube（HTTP {r.status}）")
        except Exception as e:
            print(f"[FAIL] 代理 {proxy} 无法访问 YouTube：{str(e)[:80]}")
            hard_fail.append(f"代理 {proxy} 不可用。请确认代理软件已开启，或设置正确的端口："
                             "$env:VIDEO_PROXY=\"http://127.0.0.1:<端口>\"")

    # 6. X 登录 cookie（只有采集 X 时需要）
    xc = os.environ.get("X_COOKIE", "")
    if "auth_token=" in xc:
        print("[OK] 已设置 X_COOKIE")
    else:
        print("[INFO] 未设置 X_COOKIE：采集 X 搜索结果前需要设置（获取方法见 README）")
        soft_warn.append("未设置 X_COOKIE（只影响 X 采集）")

    # 7. 国内平台
    if domestic:
        try:
            with socket.create_connection(("127.0.0.1", 9222), timeout=2):
                print("[OK] Edge 调试端口 9222 已开启")
        except OSError:
            print("[FAIL] 127.0.0.1:9222 未开启：请先运行 start_edge_debug.bat，并保持该 Edge 窗口打开")
            hard_fail.append("Edge 调试端口 9222 未开启")

        mc = os.path.join(os.path.dirname(os.path.abspath(__file__)), "domestic", "MediaCrawler", "main.py")
        venv_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "domestic", "MediaCrawler",
                               ".venv_mc", "Scripts", "python.exe")
        if os.path.exists(mc) and os.path.exists(venv_py):
            print(f"[OK] MediaCrawler：{os.path.dirname(mc)}")
        else:
            print("[FAIL] 未找到 domestic/MediaCrawler：请先运行 domestic/setup_mediacrawler.bat")
            hard_fail.append("MediaCrawler 未安装")

    print("=" * 62)
    if hard_fail:
        print("结论：以下问题需要先解决")
        for h in hard_fail:
            print("  - " + h)
        return 1
    if soft_warn:
        print("结论：可以运行。以下提示不影响采集，按需处理")
        for w in soft_warn:
            print("  - " + w)
    else:
        print("结论：全部就绪")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
