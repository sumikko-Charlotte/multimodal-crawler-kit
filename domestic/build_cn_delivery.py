#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""国内平台（微博 / 小红书）MediaCrawler 输出 → 统一字段 + 清洗 + 原始/清洗两版本。

输入：MediaCrawler/data/ 下的 jsonl
  微博   文本 data/weibo/jsonl/search_contents_<日期>.jsonl、search_comments_<日期>.jsonl
         媒体 data/wb/media/<note_id>/
  小红书 文本 data/xhs/jsonl/search_contents_<日期>.jsonl、search_comments_<日期>.jsonl
         媒体 data/xhs/media/<note_id>/
输出（写入 --event-dir）：
  raw/raw.json          原始版：转换并去重后的全部记录
  cleaned/cleaned.json  清洗版：与事件相关、且父帖仍在的记录
  cleaned/dropped.json  剔除名单：record_id + 原因 + 文本前 180 字

清洗规则放在 JSON 文件里（--rules）：
  ad         广告/营销词，命中即剔除
  offtopic   该事件常见的误命中词（如关键词歧义带来的教程类内容），命中即剔除
  topic_hit  事件相关词；帖子正文必须命中其一才保留
  评论依附于帖子：文本非空、非广告、非误命中即保留；父帖被剔除时评论一并剔除（不保留悬空评论）。

视频文件体量大，默认不随包；本地留存路径与大小写在 raw/video_local_index.json（不进交付包）。

MediaCrawler 的数据目录按日期累积，多个事件会写进同一个文件。用下面两个参数把本事件的数据挑出来：
  --dates     只读这些日期的文件，如 2026-12-04,2026-12-05
  --keywords  只保留这些关键词命中的帖子（与采集时 --keywords 一致，逗号分隔），评论随帖子

用法：
  python build_cn_delivery.py --event-dir <事件目录> --mc-data <MediaCrawler目录>/data ^
      --rules rules_warmvideo.json --dates 2026-12-04 ^
      --event-id E_WARMVIDEO_034 --topic-id T_SOCIAL_RIGHTS --event-name "暖心视频流量摆拍治理争议"
"""
import os, json, glob, re, hashlib, shutil, argparse
from datetime import datetime, timezone, timedelta

CN_TZ = timezone(timedelta(hours=8))  # 微博、小红书时间均为北京时间

IMG_EXT = (".jpg", ".png", ".jpeg", ".webp")
VID_EXT = (".mp4", ".mov", ".webm")


def log(*a):
    print(f"[{datetime.now():%H:%M:%S}]", *a, flush=True)


class Rules:
    def __init__(self, d):
        self.ad = re.compile(d["ad"], re.I) if d.get("ad") else None
        self.offtopic = re.compile(d["offtopic"], re.I) if d.get("offtopic") else None

    def clean_text(self, text):
        t = (text or "").strip()
        if len(t) < 2:
            return False
        if self.ad and self.ad.search(t):
            return False
        if self.offtopic and self.offtopic.search(t):
            return False
        return True


def read_jsonl(path):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                rows.append(json.loads(ln))
            except Exception:
                pass
    return rows


def pick(files, dates):
    """按日期后缀筛选 jsonl 文件；不传 dates 则全部保留。"""
    if not dates:
        return sorted(files)
    return sorted(f for f in files if any(os.path.basename(f).endswith(f"_{d}.jsonl") for d in dates))


def md5(s):
    return hashlib.md5(s.encode()).hexdigest()[:12]


def to_cn_time(v):
    """统一成北京时间“2026-11-23 15:57:28+08:00”。
    小红书给的是毫秒时间戳（可能是数字，也可能是数字字符串）；微博给的是上述格式的字符串。"""
    if isinstance(v, str) and re.fullmatch(r"\d{12,}", v.strip()):
        v = int(v.strip())
    if isinstance(v, (int, float)):
        try:
            return datetime.fromtimestamp(v / 1000, CN_TZ).strftime("%Y-%m-%d %H:%M:%S+08:00")
        except Exception:
            return None
    return v or None


def blank_labels():
    return {"summary": None, "primary_function": None}


def stage_media(root, mdir, nid, platform, source_url=None, image_urls=None):
    """把图片/视频复制到事件目录 media/<images|videos>/<platform>/。
    JSON 中图片、视频都只登记编号 + 来源链接 + 包内相对路径（视频未随包时路径为空串）；
    视频的本地留存路径、大小另外记入 local_index，不进交付数据。"""
    imgs, vids, local_index = [], [], []
    if isinstance(image_urls, str):
        image_urls = [u.strip() for u in image_urls.split(",") if u.strip()]
    image_urls = image_urls or []
    img_dst_dir = os.path.join(root, "media", "images", platform)
    vid_dst_dir = os.path.join(root, "media", "videos", platform)
    if os.path.isdir(mdir):
        src_files = [(p, base, None) for base, p in
                     ((os.path.basename(p), p) for p in sorted(glob.glob(os.path.join(mdir, "*"))))]
    else:
        # MediaCrawler 的媒体目录已清理：用事件目录里上次暂存的文件（<note_id>_原名）重建列表
        src_files = []
        for ddir in (img_dst_dir, vid_dst_dir):
            for p in sorted(glob.glob(os.path.join(ddir, f"{nid}_*"))):
                base = os.path.basename(p)[len(nid) + 1:]
                if base and not (os.path.basename(p) == f"{nid}_"):
                    src_files.append((p, base, ddir))
        if src_files:
            log(f"[提示] {platform} {nid} 的源媒体目录不存在，按事件目录里已暂存的 {len(src_files)} 个文件登记")
    for p, base, already in src_files:
        low = p.lower()
        if low.endswith(IMG_EXT):
            os.makedirs(img_dst_dir, exist_ok=True)
            dst_name = f"{nid}_{base}"
            dst = os.path.join(img_dst_dir, dst_name)
            if not os.path.exists(dst):
                try:
                    shutil.copy2(p, dst)
                except OSError:
                    continue
            # 小红书图片按 image_list 顺序下载成 _001、_002…；视频笔记的封面 _cover 对应列表第一张
            idx = 0
            m = re.search(r"_(\d+)\.[A-Za-z]+$", base)
            if m:
                idx = int(m.group(1)) - 1
            url = image_urls[idx] if idx < len(image_urls) else None
            imgs.append({"image_id": md5(nid + base),
                         "file_path": f"media/images/{platform}/{dst_name}", "source_url": url})
        elif low.endswith(VID_EXT):
            os.makedirs(vid_dst_dir, exist_ok=True)
            dst_name = f"{nid}_{base}"
            dst = os.path.join(vid_dst_dir, dst_name)
            if not os.path.exists(dst):
                try:
                    shutil.copy2(p, dst)
                except OSError:
                    pass
            rel = f"media/videos/{platform}/{dst_name}"
            vids.append({"video_id": md5(nid + base),
                         "source_url": source_url,
                         "file_path": rel if os.path.exists(dst) else ""})
            local_index.append({"video_id": md5(nid + base), "local_path": rel,
                                "file_size_bytes": os.path.getsize(p)})
    return imgs, vids, local_index


def dedup(records):
    """多关键词会重复命中同一帖子/评论，按 record_id 保留首次。"""
    seen, out = set(), []
    for r in records:
        if r["record_id"] in seen:
            continue
        seen.add(r["record_id"])
        out.append(r)
    return out


def load_platform(mc_data, jsonl_dirs, media_dir, platform, dates, keywords):
    """读取一个平台的内容与评论。返回 (帖子列表, 评论列表, 目录内帖子总数)。"""
    contents, comments = [], []
    for kind, bucket in (("content", contents), ("comment", comments)):
        files = []
        for d in jsonl_dirs:
            files += glob.glob(os.path.join(d, f"*{kind}*.jsonl"))
        for f in pick(files, dates):
            bucket.extend(read_jsonl(f))
    n_all = len(contents)
    if keywords:
        kws = {k.strip() for k in keywords if k.strip()}
        contents = [c for c in contents if str(c.get("source_keyword") or "").strip() in kws]
    note_ids = {str(c.get("note_id") or "") for c in contents}
    comments = [c for c in comments if not keywords or str(c.get("note_id") or "") in note_ids]
    return contents, comments, n_all


def main():
    ap = argparse.ArgumentParser(description="微博 / 小红书 MediaCrawler 输出 → 统一字段 + 清洗 + 两版本")
    ap.add_argument("--event-dir", required=True, help="事件目录（输出 raw/、cleaned/、media/）")
    ap.add_argument("--mc-data", required=True, help="MediaCrawler/data 目录")
    ap.add_argument("--rules", required=True, help="清洗规则 JSON（见 rules_warmvideo.json）")
    ap.add_argument("--event-id", required=True, help="事件编号，如 E_WARMVIDEO_034")
    ap.add_argument("--topic-id", required=True, help="主题编号，如 T_SOCIAL_RIGHTS")
    ap.add_argument("--event-name", required=True, help="事件名称")
    ap.add_argument("--dates", default="", help="只读这些日期的 jsonl，逗号分隔，如 2026-12-04,2026-12-05")
    ap.add_argument("--keywords", default="", help="只保留这些关键词命中的帖子，逗号分隔；评论随帖子")
    ap.add_argument("--platforms", default="weibo,xhs", help="要处理的平台，默认 weibo,xhs")
    args = ap.parse_args()

    root = os.path.abspath(args.event_dir)
    mc = os.path.abspath(args.mc_data)
    rules = Rules(json.load(open(args.rules, encoding="utf-8")))
    topic_hit = re.compile(json.load(open(args.rules, encoding="utf-8"))["topic_hit"], re.I)
    dates = [d.strip() for d in args.dates.split(",") if d.strip()]
    keywords = [k.strip() for k in args.keywords.split(",") if k.strip()] if args.keywords else []
    want = {p.strip() for p in args.platforms.split(",") if p.strip()}
    now = datetime.now().isoformat()
    local_index = []

    def is_relevant(text):
        if not text or len(text.strip()) < 2:
            return False
        t = text.strip()
        if not rules.clean_text(t):
            return False
        return bool(topic_hit.search(t))

    records = []
    specs = [
        # platform, jsonl 目录列表, 媒体目录, record 前缀, 平台显示名
        ("weibo", [os.path.join(mc, "weibo", "jsonl"), os.path.join(mc, "weibo")],
         os.path.join(mc, "wb", "media"), "WB", "weibo"),
        ("xhs", [os.path.join(mc, "xhs", "jsonl"), os.path.join(mc, "xhs")],
         os.path.join(mc, "xhs", "media"), "XHS", "xhs"),
    ]
    for key, jsonl_dirs, media_root, prefix, platform in specs:
        if key not in want:
            continue
        contents, comments, n_all = load_platform(mc, jsonl_dirs, media_root, platform, dates, keywords)
        for item in contents:
            nid = str(item.get("note_id") or "")
            if not nid:
                continue
            if key == "weibo":
                text = item.get("content") or ""
                url = item.get("note_url")
                published = to_cn_time(item.get("create_date_time"))
                content_extra = {}
            else:
                text = ((item.get("title") or "") + " " + (item.get("desc") or "")).strip()
                url = item.get("note_url")
                published = to_cn_time(item.get("time"))
                content_extra = {"title": item.get("title"), "description": item.get("desc")}
            imgs, vids, vidx = stage_media(root, os.path.join(media_root, nid), nid, platform,
                                           item.get("video_url") or item.get("note_url"),
                                           item.get("image_list"))
            local_index += vidx
            dtype = "video_post" if vids else "post"
            records.append({
                "record_id": f"R_{prefix}_{nid}", "event_id": args.event_id, "topic_id": args.topic_id,
                "data_type": dtype,
                "source": {"type": dtype, "platform": platform, "url": url,
                           "author_name": item.get("nickname"), "published_at": published,
                           "collected_at": now, "record_kind": "real_collected",
                           "source_keyword": item.get("source_keyword")},
                "content": {"text": text, **content_extra, "images": imgs, "videos": vids,
                            "parent_record_id": None, "context_text": None},
                "content_labels": blank_labels(), "annotations": [],
                "media_labels": {"images": [], "videos": []},
            })
        for item in comments:
            cid = str(item.get("comment_id") or md5(str(item.get("content", "")) + str(item.get("note_id", ""))))
            nid = str(item.get("note_id") or "")
            url = (f"https://m.weibo.cn/detail/{nid}" if key == "weibo"
                   else f"https://www.xiaohongshu.com/explore/{nid}")
            records.append({
                "record_id": f"R_{prefix}C_{cid}", "event_id": args.event_id, "topic_id": args.topic_id,
                "data_type": "comment",
                "source": {"type": "comment", "platform": platform, "url": url,
                           "author_name": item.get("nickname"),
                           "published_at": to_cn_time(item.get("create_date_time") or item.get("create_time")),
                           "collected_at": now, "record_kind": "real_collected"},
                "content": {"text": item.get("content") or "", "images": [], "videos": [],
                            "parent_record_id": f"R_{prefix}_{nid}" if nid else None, "context_text": None},
                "content_labels": blank_labels(), "annotations": [],
                "media_labels": {"images": [], "videos": []},
            })
        log(f"{platform}：帖子/笔记 {len(contents)} 条（目录内共 {n_all} 条），评论 {len(comments)} 条")
        if keywords and n_all != len(contents):
            log(f"  已按关键词筛选：{', '.join(keywords)}")

    records = dedup(records)
    if not records:
        log("[FAIL] 没有读到任何记录，请检查 --mc-data / --dates / --keywords")
        return 1

    # 评论的 context_text = 直接回复对象，即所属帖子/笔记的正文
    post_text = {r["record_id"]: (r["content"].get("text") or "") for r in records if r["data_type"] != "comment"}
    for r in records:
        if r["data_type"] == "comment" and r["content"].get("parent_record_id"):
            r["content"]["context_text"] = post_text.get(r["content"]["parent_record_id"]) or None

    # 原始版：全部落盘
    os.makedirs(os.path.join(root, "raw"), exist_ok=True)
    raw_path = os.path.join(root, "raw", "raw.json")
    json.dump({"event": {"event_id": args.event_id, "name": args.event_name,
                         "topic_id": args.topic_id, "language": "zh"},
               "records": records},
              open(raw_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    log(f"原始版 {len(records)} 条 -> {raw_path}")
    json.dump(local_index, open(os.path.join(root, "raw", "video_local_index.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    # 清洗版：相关性过滤
    kept, dropped = [], []
    for r in records:
        text = r["content"].get("text") or ""
        ctx = r["content"].get("context_text") or ""
        is_comment = r["data_type"] == "comment"
        # 评论只看自身文本（非空、非广告、非误命中）；帖子/笔记看正文，或所属上下文
        keep = (rules.clean_text(text) if is_comment
                else (is_relevant(text) or is_relevant(ctx)))
        if keep:
            kept.append(r)
        else:
            dropped.append({"record_id": r["record_id"], "platform": r["source"].get("platform"),
                            "reason": "off_topic_or_low_value", "text": text[:180]})

    # 不保留悬空评论：父帖被剔除时，评论一并剔除（parent_record_id 必须指向清洗版内的记录）
    post_ids = {r["record_id"] for r in kept if r["data_type"] != "comment"}
    final_kept, orphan = [], []
    for r in kept:
        pid = r["content"].get("parent_record_id")
        if r["data_type"] == "comment" and pid and pid not in post_ids:
            orphan.append({"record_id": r["record_id"], "platform": r["source"].get("platform"),
                           "reason": "orphan_comment_parent_dropped", "text": (r["content"].get("text") or "")[:180]})
            continue
        final_kept.append(r)
    kept = final_kept
    dropped.extend(orphan)

    platforms = sorted({r["source"]["platform"] for r in kept})
    doc = {
        "event": {"event_id": args.event_id, "name": args.event_name,
                  "topic_id": args.topic_id, "language": "zh"},
        "targets": [], "records": kept,
        "annotation_meta": {
            "built_at": datetime.now().isoformat(), "stage": "collection+cleaning",
            "platforms": platforms,
            "records_by_platform": {p: sum(1 for r in kept if r["source"].get("platform") == p)
                                    for p in platforms},
            "data_types": {k: sum(1 for r in kept if r["data_type"] == k)
                           for k in sorted({r["data_type"] for r in kept})},
            "records_with_annotations": 0,
            "source_note": "标注暂缓，待统一标注样例与规范下发后补充",
            "relevance_filter": "放宽口径：只剔完全无关/无价值数据",
            "dropped_count": len(dropped),
        },
    }
    os.makedirs(os.path.join(root, "cleaned"), exist_ok=True)
    cleaned_path = os.path.join(root, "cleaned", "cleaned.json")
    json.dump(doc, open(cleaned_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(dropped, open(os.path.join(root, "cleaned", "dropped.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    log(f"清洗版 {len(kept)} 条 -> {cleaned_path}（剔除 {len(dropped)}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
