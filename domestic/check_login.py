#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查国内平台登录状态：通过调试端口连接已启动的 Edge，确认微博、小红书是否已登录、搜索是否可用。

前提：已运行 start_edge_debug.bat（Edge 以独立用户目录 + 9222 调试端口启动）。
用法：python check_login.py [--port 9222]
只读取页面是否出现登录弹窗、能否看到搜索结果卡片，不输出任何 cookie 内容。
"""
import argparse, asyncio, sys
from urllib.parse import quote

XHS_SEARCH = "https://www.xiaohongshu.com/search_result?keyword=" + quote("摆拍视频")
WB_SEARCH = "https://s.weibo.com/weibo?q=" + quote("暖心视频 摆拍")


async def probe(ctx, name, url, card_selector):
    page = await ctx.new_page()
    result = {"name": name, "ok": False, "login_modal": False, "cards": 0, "note": ""}
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(6)
        await page.mouse.wheel(0, 600)
        await asyncio.sleep(2)
        txt = await page.evaluate("document.body.innerText")
        # 实测验证过的判断：未登录时页面同时出现「登录」与「扫码/手机号」；登录后不满足
        result["login_modal"] = ("登录" in txt) and ("扫码" in txt or "手机号" in txt)
        result["cards"] = await page.locator(card_selector).count()
        result["ok"] = (not result["login_modal"]) and result["cards"] > 0
        if result["login_modal"]:
            result["note"] = "页面出现登录弹窗：请在这个 Edge 窗口里登录一次，再重新检查"
        elif result["cards"] == 0:
            result["note"] = "未看到搜索结果卡片：可能是关键词无结果、页面结构变化，或触发了风控验证，请在该窗口手动看一眼"
    except Exception as e:
        result["note"] = f"打开页面失败：{str(e)[:120]}"
    finally:
        await page.close()
    return result


async def main(port):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        except Exception as e:
            print(f"[FAIL] 无法连接 127.0.0.1:{port}（{str(e)[:100]}）")
            print("       请先运行 start_edge_debug.bat，并保持它打开的 Edge 窗口不要关闭。")
            return 1
        ctx = browser.contexts[0]
        results = [
            await probe(ctx, "小红书", XHS_SEARCH, "section.note-item, .note-item, a.cover"),
            await probe(ctx, "微博", WB_SEARCH, "div.card-wrap, div.card-feed"),
        ]
        await browser.close()
    print()
    rc = 0
    for r in results:
        mark = "[OK]  " if r["ok"] else "[FAIL]"
        print(f"{mark} {r['name']}：登录提示={'有' if r['login_modal'] else '无'}，"
              f"搜索结果卡片 {r['cards']} 个" + (f"  —— {r['note']}" if r["note"] else ""))
        rc |= 0 if r["ok"] else 1
    print()
    print("可以开始采集。" if rc == 0 else "请先按上面的提示处理，再重新运行本检查。")
    return rc


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="检查微博 / 小红书登录状态")
    ap.add_argument("--port", type=int, default=9222, help="Edge 调试端口，默认 9222")
    args = ap.parse_args()
    raise SystemExit(asyncio.run(main(args.port)))
