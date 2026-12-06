#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""国外平台（X / YouTube）采集结果 → 统一字段 + 相关性清洗 + 原始/清洗两版本。

输入：scrape_x_fast.py / scrape_youtube_fast.py 的输出 JSON（可传多个，按 record_id 去重，先传的优先）。
输出（写入 --event-dir）：
  raw/raw.json          原始版：转换后的全部记录（未做相关性过滤）
  cleaned/cleaned.json  清洗版：只保留与事件相关的记录
  cleaned/dropped.json  剔除名单：record_id + 原因 + 文本前 180 字

搜索结果页里的视频简介是预览片段（约 140 字，以省略号结尾），发布时间是 “2w ago” 这类相对时间。
用 fetch_youtube_meta.py 打开视频页补抓完整简介和发布日期，再通过 --yt-meta 传进来：
  - 视频帖用完整简介，发布时间用视频页日期（UTC，精确到日）
  - 发布时间统一成 X 的格式 “Sat Nov 28 01:01:03 +0000 2026”
  - 评论网页端只给相对时间，按抓取时间回推（天、周较准，月、年是估算）
  - 没有补抓到的视频退回预览片段和相对时间回推，数量写在 annotation_meta.published_time_note

相关性规则放在 JSON 文件里（--rules），换事件只需换规则文件，不用改代码：
  strong + second  同时命中 → 相关
  any_of           命中任一 → 相关
评论可由其所属视频/帖子的上下文（context_text）命中。

用法：
  python build_en_delivery.py --event-dir <事件目录> ^
      --x <事件目录>/raw/x_scraped/x_multi.json ^
      --yt <事件目录>/raw/youtube/youtube.json <事件目录>/raw/youtube/youtube_more.json ^
      --yt-meta <事件目录>/raw/youtube/watch_meta.json ^
      --rules examples/rules_waymo.json ^
      --event-id E_WAYMO_026 --topic-id T_TECH_INTERNET --event-name "Waymo 校车安全召回补救调查争议"
"""
import os, json, re, glob, argparse, hashlib
from datetime import datetime, timezone, timedelta

TZ_OFFSET_HOURS = 8  # 抓取脚本写的 collected_at / scraped_at 是本机本地时间（东八区）


def log(*a):
    print(f"[{datetime.now():%H:%M:%S}]", *a, flush=True)


def blank_labels():
    return {"summary": None, "primary_function": None}


WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
UNIT_DAYS = {"second": 1 / 86400, "minute": 1 / 1440, "hour": 1 / 24, "day": 1,
             "week": 7, "month": 30.44, "year": 365.25}


def fmt_utc(dt):
    """UTC 时间 → X 的时间格式：Sat Nov 28 01:01:03 +0000 2026"""
    return f"{WD[dt.weekday()]} {MON[dt.month - 1]} {dt.day:02d} {dt:%H:%M:%S} +0000 {dt.year}"


def to_utc(naive):
    """本机本地时间（抓取脚本写的 naive isoformat）→ UTC。"""
    return naive.replace(tzinfo=timezone(timedelta(hours=TZ_OFFSET_HOURS))).astimezone(timezone.utc)


def rel_to_utc(text, base_utc):
    """“2w ago”“10 days ago (edited)”“3 weeks ago” → base - N 个单位。月、年按平均天数折算，是估算值。"""
    m = re.search(r"(\d+)\s*(second|minute|hour|day|week|month|year)s?\b", text or "")
    if not m:
        return None
    return base_utc - timedelta(days=int(m.group(1)) * UNIT_DAYS[m.group(2)])


def published_from_meta(rel_text, scraped_at, ymeta):
    """视频发布时间。返回 (时间字符串, 精度)：day = 视频页日期；estimated = 相对时间回推；none = 无法换算。"""
    if ymeta and ymeta.get("published"):
        dt = datetime.strptime(ymeta["published"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return fmt_utc(dt), "day"
    return published_from_relative(rel_text, scraped_at)


def published_from_relative(rel_text, scraped_at):
    if scraped_at and rel_text:
        try:
            dt = rel_to_utc(rel_text, to_utc(datetime.fromisoformat(scraped_at)))
        except ValueError:
            dt = None
        if dt:
            return fmt_utc(dt), "estimated"
    return rel_text or None, "none"


class Rules:
    def __init__(self, d):
        self.strong = re.compile(d["strong"], re.I) if d.get("strong") else None
        self.second = re.compile(d["second"], re.I) if d.get("second") else None
        self.any_of = re.compile(d["any_of"], re.I) if d.get("any_of") else None

    def relevant(self, text):
        if not text or len(text.strip()) < 4:
            return False
        t = text.strip()
        if self.strong and self.second and self.strong.search(t) and self.second.search(t):
            return True
        if self.any_of and self.any_of.search(t):
            return True
        return False


def from_x(tweet, meta):
    dtype = "comment" if tweet.get("parent_id") else "post"
    return {
        "record_id": f"R_X_{tweet['id']}",
        "event_id": meta["event_id"], "topic_id": meta["topic_id"], "data_type": dtype,
        "source": {"type": dtype, "platform": "X", "url": tweet.get("url"),
                   "author_handle": tweet.get("author"), "author_name": tweet.get("author_name"),
                   "published_at": tweet.get("created_at"), "collected_at": meta["now"],
                   "record_kind": "real_collected"},
        "content": {
            "text": tweet.get("text") or "",
            "images": [{"image_id": im["image_id"], "file_path": im.get("file_path", ""),
                        "source_url": im.get("source_url")} for im in (tweet.get("images") or [])],
            "videos": [{"video_id": v["video_id"], "file_path": v.get("file_path", ""),
                        "source_url": v.get("source_url")} for v in (tweet.get("videos") or [])],
            "parent_record_id": f"R_X_{tweet['parent_id']}" if tweet.get("parent_id") else None,
            "context_text": tweet.get("context_text")},
        "content_labels": blank_labels(), "annotations": [],
        "media_labels": {"images": [], "videos": []},
    }


def from_yt_video(v, meta, ymeta=None, scraped_at=None):
    """ymeta 是视频页补抓结果（fetch_youtube_meta.py）；没有时退回搜索结果里的预览片段。
    视频页显示「未添加简介」时 description 就是空串，不再退回预览片段。"""
    title = (ymeta or {}).get("title") or v.get("title")
    description = ymeta["description"] if ymeta and "description" in ymeta else v.get("description")
    published, _ = published_from_meta(v.get("published"), scraped_at, ymeta)
    views = ((ymeta or {}).get("views") or "").replace(",", "") or v.get("views")
    text = (title or "") + ". " + (description or "")
    imgs = [{"image_id": f"YT_{v['video_id']}_thumb", "file_path": v["thumb_file"],
             "source_url": v.get("thumb")}] if v.get("thumb_file") else []
    return {
        "record_id": f"R_YT_{v['video_id']}",
        "event_id": meta["event_id"], "topic_id": meta["topic_id"], "data_type": "video_post",
        "source": {"type": "video_post", "platform": "YouTube", "url": v.get("url"),
                   "author_name": v.get("channel"), "published_at": published,
                   "collected_at": meta["now"], "record_kind": "real_collected",
                   "views": views, "length": v.get("length"), "video_id": v.get("video_id")},
        "content": {"text": text.strip(), "title": title, "description": description,
                    "images": imgs,
                    "videos": [{"video_id": v["video_id"], "file_path": v.get("video_file", ""),
                                "source_url": v.get("url")}],
                    "parent_record_id": None, "context_text": None},
        "content_labels": blank_labels(), "annotations": [],
        "media_labels": {"images": [], "videos": []},
    }


def from_yt_comment(c, meta, scraped_at=None):
    published, _ = published_from_relative(c.get("published"), scraped_at)
    return {
        "record_id": "R_YTC_" + hashlib.md5(
            (c.get("video_id", "") + c.get("text", "")).encode()).hexdigest()[:12],
        "event_id": meta["event_id"], "topic_id": meta["topic_id"], "data_type": "comment",
        "source": {"type": "comment", "platform": "YouTube",
                   "url": f"https://www.youtube.com/watch?v={c.get('video_id')}",
                   "author_name": c.get("author"), "published_at": published,
                   "collected_at": meta["now"], "record_kind": "real_collected",
                   "likes": c.get("likes")},
        "content": {"text": c.get("text") or "", "context_text": c.get("video_title"),
                    "images": [], "videos": [], "parent_record_id": f"R_YT_{c.get('video_id')}"},
        "content_labels": blank_labels(), "annotations": [],
        "media_labels": {"images": [], "videos": []},
    }


def find_file(idv, pool, root, prefixes=("", "YT_", "IMG_V_", "VID_")):
    """按编号在媒体文件列表里找真实文件，返回相对事件目录的路径；找不到返回空串。"""
    if not idv:
        return ""
    for pre in prefixes:
        for ext in ("", ".jpg", ".png", ".jpeg", ".webp", ".mp4", ".webm"):
            hits = [p for p in pool if os.path.basename(p).startswith(pre + str(idv))
                    and (not ext or p.lower().endswith(ext))]
            if hits:
                return os.path.relpath(hits[0], root).replace("\\", "/")
    # 宽松：文件名包含该编号
    for p in pool:
        if str(idv) in os.path.basename(p):
            return os.path.relpath(p, root).replace("\\", "/")
    return ""


def collect_files(base, exts):
    """递归收集 base 下指定后缀的文件。"""
    if not os.path.isdir(base):
        return []
    return [os.path.join(dp, f) for dp, _, fs in os.walk(base) for f in fs
            if f.lower().endswith(exts)]


def fix_media_paths(records, root):
    """把 images/videos 的 file_path 统一成「包内相对路径」，指向真实存在的文件。"""
    img_files = collect_files(os.path.join(root, "media", "images"), (".jpg", ".png", ".jpeg", ".webp"))
    vid_files = collect_files(os.path.join(root, "media", "videos"), (".mp4", ".mov", ".webm"))
    fixed = 0
    for r in records:
        content = r.get("content", {})
        for im in content.get("images", []):
            rid = im.get("image_id") or ""
            if rid.startswith("YT_") and rid.endswith("_thumb"):
                rid = rid[3:-6]
            im["file_path"] = find_file(rid, img_files, root)
            fixed += bool(im["file_path"])
        for v in content.get("videos", []):
            v["file_path"] = find_file(v.get("video_id") or "", vid_files, root)
            fixed += bool(v["file_path"])
    return fixed


def dedup(records):
    seen, out = set(), []
    for r in records:
        if r["record_id"] in seen:
            continue
        seen.add(r["record_id"])
        out.append(r)
    return out


def time_note(precision, n_meta):
    n_day, n_est, n_none = precision.count("day"), precision.count("estimated"), precision.count("none")
    return ("发布时间统一为 UTC，格式同 X 记录（Sat Nov 28 01:01:03 +0000 2026）。"
            f"YouTube 视频发布日期取自视频详情页，精确到日，当日时刻记为 00:00:00（{n_day} 条）；"
            f"另有 {n_est} 条按抓取时间由相对时间回推，{n_none} 条无法换算。"
            "YouTube 评论网页端只提供相对时间，均按抓取时间回推，天、周较准，月、年为估算。")


def main():
    ap = argparse.ArgumentParser(description="X / YouTube 采集结果 → 统一字段 + 清洗 + 两版本")
    ap.add_argument("--event-dir", required=True, help="事件目录（内含 media/images、media/videos）")
    ap.add_argument("--x", nargs="*", default=[], help="scrape_x_fast.py 的输出 JSON（可多个）")
    ap.add_argument("--yt", nargs="*", default=[], help="scrape_youtube_fast.py 的输出 JSON（可多个）")
    ap.add_argument("--yt-meta", nargs="*", default=[],
                    help="fetch_youtube_meta.py 的输出 JSON（可多个）：完整简介 + 绝对发布日期")
    ap.add_argument("--rules", required=True, help="相关性规则 JSON（见 examples/）")
    ap.add_argument("--event-id", required=True, help="事件编号，如 E_WAYMO_026")
    ap.add_argument("--topic-id", required=True, help="主题编号，如 T_TECH_INTERNET")
    ap.add_argument("--event-name", required=True, help="事件名称")
    args = ap.parse_args()

    root = os.path.abspath(args.event_dir)
    rules = Rules(json.load(open(args.rules, encoding="utf-8")))
    meta = {"event_id": args.event_id, "topic_id": args.topic_id, "now": datetime.now().isoformat()}
    yt_meta, precision = {}, []
    for f in args.yt_meta:
        yt_meta.update(json.load(open(f, encoding="utf-8")))

    records, n_x_post, n_x_reply, n_yt_v, n_yt_c = [], 0, 0, 0, 0
    for f in args.x:
        if not os.path.exists(f):
            log(f"[跳过] X 文件不存在：{f}")
            continue
        xd = json.load(open(f, encoding="utf-8"))
        for t in xd.get("tweets", []):
            records.append(from_x(t, meta))
        n_x_post += len(xd.get("tweets", []))
        for t in xd.get("replies", []):
            records.append(from_x(t, meta))
        n_x_reply += len(xd.get("replies", []))
    for f in args.yt:
        if not os.path.exists(f):
            log(f"[跳过] YouTube 文件不存在：{f}")
            continue
        yd = json.load(open(f, encoding="utf-8"))
        scraped_at = yd.get("scraped_at")
        for v in yd.get("videos", []):
            _, prec = published_from_meta(v.get("published"), scraped_at, yt_meta.get(v.get("video_id")))
            precision.append(prec)
            records.append(from_yt_video(v, meta, yt_meta.get(v.get("video_id")), scraped_at))
        n_yt_v += len(yd.get("videos", []))
        for c in yd.get("comments", []):
            records.append(from_yt_comment(c, meta, scraped_at))
        n_yt_c += len(yd.get("comments", []))
    log(f"读取：X {n_x_post} 原帖 + {n_x_reply} 评论；YouTube {n_yt_v} 视频 + {n_yt_c} 评论")
    log(f"视频页元数据 {len(yt_meta)} 条：日期精确 {precision.count('day')}，回推 {precision.count('estimated')}，"
        f"无法换算 {precision.count('none')}")

    records = dedup(records)
    if not records:
        log("[FAIL] 没有读到任何记录，请检查 --x / --yt 路径")
        return 1

    # 原始版：相关性过滤之前的全部记录（已去重），媒体路径统一为相对路径
    fix_media_paths(records, root)
    os.makedirs(os.path.join(root, "raw"), exist_ok=True)
    raw_path = os.path.join(root, "raw", "raw.json")
    json.dump({"event": {"event_id": args.event_id, "name": args.event_name,
                         "topic_id": args.topic_id, "language": "en"},
               "records": records},
              open(raw_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    log(f"原始版 {len(records)} 条 -> {raw_path}")

    # 清洗版：只保留与事件相关的记录
    kept, dropped = [], []
    for r in records:
        text = r["content"].get("text") or ""
        ctx = r["content"].get("context_text") or ""
        if rules.relevant(text) or rules.relevant(ctx):
            kept.append(r)
        else:
            dropped.append({"record_id": r["record_id"], "platform": r["source"].get("platform"),
                            "reason": "off_topic_or_low_value", "text": text[:180]})

    platforms = sorted({r["source"]["platform"] for r in kept})
    doc = {
        "event": {"event_id": args.event_id, "name": args.event_name,
                  "topic_id": args.topic_id, "language": "en"},
        "targets": [],
        "records": kept,
        "annotation_meta": {
            "built_at": datetime.now().isoformat(),
            "stage": "collection+cleaning",
            "platforms": platforms,
            "records_by_platform": {p: sum(1 for r in kept if r["source"].get("platform") == p)
                                    for p in platforms},
            "data_types": {k: sum(1 for r in kept if r["data_type"] == k)
                           for k in sorted({r["data_type"] for r in kept})},
            "records_with_annotations": 0,
            "source_note": "标注暂缓，待统一标注样例与规范下发后补充",
            "relevance_filter": "放宽口径：只剔完全无关/无价值数据",
            "dropped_count": len(dropped),
            "published_time_note": time_note(precision, len(yt_meta)),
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
