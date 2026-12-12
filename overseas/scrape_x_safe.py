#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""X 采集安全版：不登录、不使用账号 cookie、低频率。

背景：2026-12-12 使用账号 cookie 的 X 采集触发风控导致账号被封。
本脚本改为两条免登录路线，默认 Nitter RSS，可选 snscrape：

1) Nitter 公共镜像的 RSS 搜索（无需任何账号，请求间隔默认 6 秒）：
   python scrape_x_safe.py --queries-file q.txt --engine nitter --out x_raw.json
2) snsrape（如本机安装且接口可用）：
   python scrape_x_safe.py --queries-file q.txt --engine snscrape --out x_raw.json

约束：默认每个检索式最多 40 条、最多 4 个检索式；不抓评论、不下载视频文件；
只产出与 build_en_delivery.py 兼容的 tweets 字段，供后续清洗使用。

注意：公共 Nitter 实例随时可能失效，请通过 --instances-file 换成当前可用实例；
本脚本不会重试失败实例超过一次，避免高频请求。
"""
import argparse
import html
import json
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_INSTANCES = [
    "https://nitter.net",
    "https://nitter.poast.org",
    "https://nitter.privacyredirect.com",
]


def log(*a):
    print(f"[{datetime.now():%H:%M:%S}]", *a, flush=True)


def strip_tags(s):
    s = re.sub(r"<br\s*/?>", "\n", s or "", flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def norm_url(u):
    if not u:
        return ""
    m = re.search(r"(/[^/]+/status/\d+)", u)
    return "https://x.com" + m.group(1) if m else u


def tweet_id(url):
    m = re.search(r"/status/(\d+)", url or "")
    return m.group(1) if m else ""


def make_tweet(text, url, author, created, images=None, videos=None, query=""):
    tid = tweet_id(url)
    return {
        "id": tid,
        "url": url,
        "author": author,
        "author_name": author,
        "created_at": created,
        "text": re.sub(r"\s+", " ", text or "").strip(),
        "images": [{"image_id": f"IMG_X_{tid}_{i:04d}", "source_url": u, "file_path": ""}
                   for i, u in enumerate(images or [], 1)],
        "videos": [{"video_id": f"VID_X_{tid}_{i:04d}", "source_url": url, "file_path": ""}
                   for i in range(len(videos or []))],
        "parent_id": None,
        "context_text": None,
        "query_hit": True,
        "query": query,
    }


def fetch_rss(instance, query, timeout):
    url = instance.rstrip("/") + "/search/rss?f=tweets&q=" + urllib.parse.quote(query)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def parse_rss(data, query):
    root = ET.fromstring(data)
    out = []
    for item in root.findall(".//item"):
        link = norm_url((item.findtext("link") or "").strip())
        desc = item.findtext("description") or ""
        author = (item.findtext("author") or "").split("@")[-1].strip()
        if not author:
            m = re.search(r"https?://x\.com/([^/]+)/status/", link)
            author = m.group(1) if m else ""
        created = item.findtext("pubDate") or datetime.now(timezone.utc).isoformat()
        imgs = re.findall(r'<img[^>]+src="([^"]+)"', desc)
        vids = re.findall(r"<video", desc, flags=re.I)
        out.append(make_tweet(strip_tags(desc), link, author, created, imgs, vids, query))
    return out


def run_nitter(queries, instances, limit, delay, timeout):
    tweets, seen = [], set()
    for q in queries:
        got = 0
        for inst in instances:
            if got >= limit:
                break
            try:
                rows = parse_rss(fetch_rss(inst, q, timeout), q)
                log(f"  {inst} / {q}: {len(rows)} 条")
            except Exception as e:
                log(f"  {inst} 失败：{str(e)[:80]}")
                continue
            for t in rows:
                if not t["id"] or t["id"] in seen:
                    continue
                seen.add(t["id"])
                tweets.append(t)
                got += 1
                if got >= limit:
                    break
            time.sleep(delay)
        log(f"检索式 {q!r} 累计 {len(tweets)} 条")
        if len(tweets) >= limit * len(queries):
            break
    return tweets


def run_snscrape(queries, limit):
    tweets, seen = [], set()
    for q in queries:
        try:
            p = subprocess.run(["snscrape", "--jsonl", "twitter-search", q],
                               capture_output=True, text=True, timeout=180, check=False)
        except FileNotFoundError:
            log("未安装 snscrape：pip install snscrape")
            break
        for line in p.stdout.splitlines():
            try:
                d = json.loads(line)
            except Exception:
                continue
            url = d.get("url") or ""
            if not url:
                continue
            author = (d.get("author") or {}).get("username", "")
            imgs = d.get("images") or []
            videos = d.get("videos") or []
            t = make_tweet(d.get("content") or "", url, author,
                           d.get("date") or datetime.now(timezone.utc).isoformat(),
                           imgs, videos, q)
            if t["id"] and t["id"] not in seen:
                seen.add(t["id"])
                tweets.append(t)
                if len([x for x in tweets if x.get("query") == q]) >= limit:
                    break
        log(f"检索式 {q!r} 累计 {len(tweets)} 条")
    return tweets


def main():
    ap = argparse.ArgumentParser(description="免登录、低频率的 X 采集骨架")
    ap.add_argument("--queries-file", required=True)
    ap.add_argument("--queries", type=int, default=4)
    ap.add_argument("--limit", type=int, default=40, help="每个检索式最多多少条")
    ap.add_argument("--engine", choices=("nitter", "snscrape"), default="nitter")
    ap.add_argument("--instances-file", default=None, help="每行一个 Nitter 实例地址")
    ap.add_argument("--delay", type=float, default=6.0, help="请求间隔秒数，勿调太小")
    ap.add_argument("--timeout", type=int, default=20)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    queries = [ln.strip() for ln in Path(args.queries_file).read_text(encoding="utf-8").splitlines()
               if ln.strip() and not ln.startswith("#")][:args.queries]
    if args.instances_file:
        instances = [ln.strip() for ln in Path(args.instances_file).read_text(encoding="utf-8").splitlines()
                     if ln.strip() and not ln.startswith("#")]
    else:
        instances = DEFAULT_INSTANCES
    log(f"engine={args.engine}，检索式 {len(queries)} 条，每式上限 {args.limit}，实例 {len(instances)} 个")

    tweets = run_nitter(queries, instances, args.limit, args.delay, args.timeout) \
        if args.engine == "nitter" else run_snscrape(queries, args.limit)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "query": queries, "scraped_at": datetime.now().isoformat(),
        "method": f"no-login {args.engine}", "count": len(tweets),
        "tweets": tweets, "replies": [],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"✓ {len(tweets)} 条 -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
