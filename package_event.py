#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""事件交付打包（国内、国外平台同一口径）。包内目录按统一规范：
  data/raw.json          原始版
  data/cleaned.json      清洗后的最终数据
  process/dropped.json   清洗过程文件（剔除名单）
  media/images/…         图片：帖子/笔记自带的原配图、视频缩略图，真实文件随包
  media/videos/…         视频：体积大，默认不随包，JSON 中保留编号、来源链接；另选最小的 N 个随包作为样本
JSON 内的媒体路径统一为包内相对路径（media/images/…）；未随包的视频 file_path 置空。

用法：
  python package_event.py --event-dir <事件目录>                # 生成在事件目录下
  python package_event.py --event-dir <事件目录> --video-limit 0  # 不带任何视频文件
  python package_event.py --event-dir <事件目录> --out <zip路径>  # 指定输出位置
"""
import os, json, argparse, zipfile
from datetime import datetime


def log(*a):
    print(f"[{datetime.now():%H:%M:%S}]", *a, flush=True)


def strip_video_files(obj, keep_paths):
    """视频字段保留编号与来源链接；不在随包名单里的视频 file_path 置空。"""
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            if k == "videos" and isinstance(v, list):
                for item in v:
                    if isinstance(item, dict) and item.get("file_path") not in keep_paths:
                        item["file_path"] = ""
            elif k == "video_path" and obj[k] not in keep_paths:
                obj[k] = ""
            else:
                strip_video_files(v, keep_paths)
    elif isinstance(obj, list):
        for x in obj:
            strip_video_files(x, keep_paths)


def walk_files(base, exts, root):
    """递归收集 base 下指定后缀的文件，返回 (绝对路径, 相对事件目录的路径, 大小)。"""
    out = []
    if not os.path.isdir(base):
        return out
    for dirpath, _, filenames in os.walk(base):
        for fn in filenames:
            if fn.lower().endswith(exts):
                p = os.path.join(dirpath, fn)
                out.append((p, os.path.relpath(p, root).replace("\\", "/"), os.path.getsize(p)))
    return out


def collect(root, video_limit):
    """收集要打包的文件。返回 (json 列表, 图片列表, 随包视频列表, 视频总数)。"""
    json_files = []
    # (事件目录内路径, 包内路径)
    for rel, arc in [("raw/raw.json", "data/raw.json"), ("cleaned/cleaned.json", "data/cleaned.json"),
                     ("cleaned/dropped.json", "process/dropped.json")]:
        p = os.path.join(root, rel)
        if os.path.exists(p):
            json_files.append((p, arc))
        elif rel.endswith("dropped.json"):
            log(f"[提示] 没有 {rel}，包内不带剔除名单")
        else:
            log(f"[警告] 缺少 {rel}，请先运行 build_*_delivery.py")
    imgs = walk_files(os.path.join(root, "media", "images"), (".jpg", ".png", ".jpeg", ".webp"), root)
    vids = walk_files(os.path.join(root, "media", "videos"), (".mp4", ".mov", ".webm"), root)
    vids_in_pkg = sorted(vids, key=lambda x: x[2])[:max(video_limit, 0)]
    return json_files, imgs, vids_in_pkg, len(vids)


def main():
    ap = argparse.ArgumentParser(description="事件交付打包")
    ap.add_argument("--event-dir", required=True)
    ap.add_argument("--video-limit", type=int, default=12,
                    help="随包提交的真实视频文件数（选最小的 N 个，0 表示不带视频）")
    ap.add_argument("--out", default=None, help="zip 输出路径；默认生成在事件目录下")
    ap.add_argument("--list", action="store_true",
                    help="只列出将打包的文件，不生成 zip（stdout 每行一个包内路径，摘要输出到 stderr）")
    args = ap.parse_args()
    root = os.path.abspath(args.event_dir)
    name = os.path.basename(root)

    json_files, imgs, vids_in_pkg, n_vids = collect(root, args.video_limit)
    files = json_files + imgs + vids_in_pkg
    keep = {rel for _, rel, _ in vids_in_pkg}

    if args.list:
        import sys
        for p, rel in json_files:
            d = json.load(open(p, encoding="utf-8"))
            before = []
            def gather(o):
                if isinstance(o, dict):
                    for k, v in o.items():
                        if k == "file_path" and isinstance(v, str) and v:
                            before.append(v)
                        else:
                            gather(v)
                elif isinstance(o, list):
                    for x in o:
                        gather(x)
            gather(d)
            strip_video_files(d, keep)
            cleared = sum(1 for v in before if v.startswith("media/videos/") and v not in keep)
            kept = sum(1 for v in before if v in keep)
            print(f"{rel}: 视频路径将清空 {cleared} 个，保留（随包）{kept} 个", file=sys.stderr)
        for entry in files:
            print(entry[1])
        print(f"共 {len(files)} 个文件：JSON {len(json_files)}，图片 {len(imgs)}，"
              f"视频 {len(vids_in_pkg)}/{n_vids}", file=sys.stderr)
        return None

    zpath = args.out or os.path.join(root, f"{name}_原始与清洗版交付_{datetime.now():%Y%m%d}.zip")
    os.makedirs(os.path.dirname(os.path.abspath(zpath)), exist_ok=True)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for entry in files:
            p, rel = entry[0], entry[1]
            if rel.endswith(".json"):
                d = json.load(open(p, encoding="utf-8"))
                strip_video_files(d, keep)
                z.writestr(rel, json.dumps(d, ensure_ascii=False, indent=2))
            else:
                z.write(p, rel)
    log(f"打包完成 {zpath}（{os.path.getsize(zpath)/1e6:.1f}MB，{len(files)} 文件；"
        f"图片 {len(imgs)}，视频随包 {len(vids_in_pkg)}/{n_vids}）")
    return zpath


if __name__ == "__main__":
    main()
