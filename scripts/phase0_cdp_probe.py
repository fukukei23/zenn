#!/usr/bin/env python3
"""Phase0単体実験: CDP経由でWindows ChromeからZenn dashboardを取得できるか判定する。

使い方: python3 scripts/phase0_cdp_probe.py
出力: 判定JSON（stdout）・exit 0=PASS / 1=FAIL / 2=接続不可
合格条件（spec §4）: HTTP 200・ログイン済み・title/views欠落0
"""
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

CDP_PORT = 9444
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repost_collect_metrics import zenn_collect  # noqa: E402  # 既存抽出JSを流用（path設定後にimport）


def resolve_cdp_url() -> str:
    """CDP URLを解決する（NATモード=WindowsゲートウェイIP・mirrored時=127.0.0.1フォールバック）。"""
    try:
        gw = subprocess.run(
            ["ip", "route", "show", "default"],
            capture_output=True, text=True, timeout=5,
        ).stdout.split()
        if len(gw) >= 3:
            return f"http://{gw[2]}:{CDP_PORT}"
    except Exception:
        pass
    return f"http://127.0.0.1:{CDP_PORT}"


def main() -> int:
    cdp_url = resolve_cdp_url()
    try:
        with urllib.request.urlopen(f"{cdp_url}/json/version", timeout=5) as r:
            version = json.loads(r.read())
        print(f"CDP到達OK: {version.get('Browser', '?')}")
    except Exception as e:
        print(json.dumps({"verdict": "UNREACHABLE", "reason": str(e)}))
        return 2

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cdp_url)
        ctx = browser.contexts[0]
        page = ctx.new_page()
        resp = page.goto(
            "https://zenn.dev/dashboard/stats",
            wait_until="domcontentloaded",
            timeout=30000,
        )
        status = resp.status if resp else 0
        if status != 200 or "/enter" in page.url or "/sign_in" in page.url:
            print(json.dumps({
                "verdict": "FAIL",
                "reason": "login_redirect_or_non200",
                "status": status,
                "url": page.url,
            }, ensure_ascii=False))
            return 1
        page.wait_for_timeout(5000)
        for _ in range(20):
            btn = page.locator('button:has-text("もっと読み込む")')
            if btn.count() == 0:
                break
            btn.first.click()
            page.wait_for_timeout(2000)
        rows = zenn_collect(page)
        invalid = [
            r for r in rows
            if not r.get("slug") or not r.get("title") or r.get("views") is None
        ]
        result = {
            "verdict": "PASS" if rows and not invalid else "FAIL",
            "status": status,
            "rows": len(rows),
            "invalid": len(invalid),
        }
        print(json.dumps(result, ensure_ascii=False))
        browser.close()
        return 0 if result["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
