#!/usr/bin/env python3
"""Zenn側日次収集: Windows Chrome+CDP接続でダッシュボードを取得してmetrics.jsonlに追記する。

使い方: python3 scripts/repost_zenn_cdp_collect.py
終了コード: 0=成功 / 1=収集または検証失敗 / 2=CDP接続不可
spec: docs/superpowers/specs/2026-12-15-zenn-metrics-cdp-collect-design.md
"""
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repost_collect_metrics import append_rows, zenn_collect  # noqa: E402

CDP_PORT = 9444
POWERSHELL_CANDIDATES = [
    "powershell.exe",
    "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
]


def powershell() -> str:
    """powershell.exeを解決する（cron環境はPATHに/mnt/cが無いためフルパスフォールバック）。"""
    for cand in POWERSHELL_CANDIDATES:
        if shutil.which(cand):
            return cand
    return POWERSHELL_CANDIDATES[-1]
CHROME_PROFILE = r"C:\Users\yn441\AppData\Local\zenn-metrics-profile"
PID_FILE = Path.home() / ".cache" / "repost-metrics" / "zenn-chrome.pid"
LAUNCH_WAIT_SEC = 20
LAUNCH_RETRY = 5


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


def is_login_redirect(url: str) -> bool:
    """ZennのログインURL（/enter・/sign_in）への遷移を検知する。"""
    return "/enter" in url or "/sign_in" in url


def validate_rows(rows: list[dict]) -> list[dict]:
    """title/views欠落の行を返す（空なら合格・2026-11-22 title=null事故の恒久策）。"""
    return [
        r for r in rows
        if not r.get("slug") or not r.get("title") or r.get("views") is None
    ]


def notify_discord(message: str) -> None:
    """Discord通知（webhook未設定時は無音スキップ）。"""
    url = os.environ.get("DISCORD_WEBHOOK_URL", "")
    if not url:
        return
    try:
        import requests

        requests.post(url, json={"content": message}, timeout=15)
    except Exception as e:
        print(f"Discord通知失敗: {e}", file=sys.stderr)


def cdp_reachable(cdp_url: str) -> bool:
    """CDPポート到達チェック。"""
    try:
        with urllib.request.urlopen(f"{cdp_url}/json/version", timeout=5):
            return True
    except Exception:
        return False


def launch_chrome() -> int | None:
    """Windows Chromeを専用プロファイル+CDPポートで起動しPIDを記録・返す。"""
    cmd = (
        "Start-Process chrome -ArgumentList "
        f"'--user-data-dir={CHROME_PROFILE}','--remote-debugging-port=9445','--no-first-run' "
        "-PassThru | Select-Object -ExpandProperty Id"
    )
    try:
        out = subprocess.run(
            [powershell(), "-NoProfile", "-Command", cmd],
            capture_output=True, text=True, timeout=30, check=True,
        ).stdout.strip()
        pid = int(out.splitlines()[-1])
        PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        PID_FILE.write_text(str(pid))
        return pid
    except Exception as e:
        print(f"Chrome起動失敗: {e}", file=sys.stderr)
        return None


def kill_chrome(pid: int) -> bool:
    """記録PIDのみ終了し消滅を確認する（残存時はtaskkillフォールバック）。"""
    subprocess.run(
        [powershell(), "-NoProfile", "-Command",
         f"Stop-Process -Id {pid} -Force -ErrorAction SilentlyContinue"],
        capture_output=True, timeout=30,
    )
    time.sleep(2)
    check = subprocess.run(
        [powershell(), "-NoProfile", "-Command",
         f"if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ 'REMAINS' }} else {{ 'TERMINATED' }}"],
        capture_output=True, text=True, timeout=30,
    ).stdout.strip()
    if check == "TERMINATED":
        return True
    subprocess.run(
        [powershell(), "-NoProfile", "-Command", f"taskkill /PID {pid} /F"],
        capture_output=True, timeout=30,
    )
    return False


def collect(cdp_url: str) -> list[dict]:
    """CDP接続してZenn dashboardの記事別ビューを抽出する。"""
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cdp_url)
        ctx = browser.contexts[0]
        page = ctx.new_page()
        resp = page.goto(
            "https://zenn.dev/dashboard/stats",
            wait_until="domcontentloaded", timeout=30000,
        )
        status = resp.status if resp else 0
        if status != 200 or is_login_redirect(page.url):
            notify_discord(
                "[zenn-metrics] Zennログイン切れ: Windows Chrome（専用プロファイル）で"
                "zenn.dev/enter に手動ログインしてください"
            )
            browser.close()
            raise RuntimeError(f"login_redirect_or_non200: status={status} url={page.url}")
        page.wait_for_timeout(5000)
        for _ in range(20):
            btn = page.locator('button:has-text("もっと読み込む")')
            if btn.count() == 0:
                break
            try:
                # 展開完了後もボタンがdisabledのまま残ることがある（2026-12-15実測）
                btn.first.click(timeout=3000)
            except Exception:
                break
            page.wait_for_timeout(2000)
        rows = zenn_collect(page)
        browser.close()
        return rows


def main() -> int:
    cdp_url = resolve_cdp_url()
    pid = None
    try:
        if not cdp_reachable(cdp_url):
            pid = launch_chrome()
            if pid is None:
                notify_discord("[zenn-metrics] Windows Chrome起動失敗（portproxy/プロファイル要確認）")
                return 2
            for _ in range(LAUNCH_RETRY):
                if cdp_reachable(cdp_url):
                    break
                time.sleep(LAUNCH_WAIT_SEC / LAUNCH_RETRY)
            else:
                notify_discord("[zenn-metrics] CDP到達不可（Chrome起動したが9444に届かない・portproxy要確認）")
                return 2
        rows = collect(cdp_url)
        invalid = validate_rows(rows)
        if invalid:
            notify_discord(
                f"[zenn-metrics] ymlパース検証失敗: title/views欠落{len(invalid)}件・収集を中止"
            )
            return 1
        if not rows:
            print("warn: 抽出0件（記事が0本の可能性・要確認）", file=sys.stderr)
        written = append_rows("zenn", rows)
        print(f"done: {len(rows)}行取得・{written}行追記")
        return 0
    finally:
        if pid is not None:
            if not kill_chrome(pid):
                notify_discord(f"[zenn-metrics] Chrome終了確認失敗（PID {pid}残存・手動確認推奨）")


if __name__ == "__main__":
    sys.exit(main())
