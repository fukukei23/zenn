# zenn-metrics CDP方式収集 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Zenn側記事ビュー収集を、Windows Chrome+CDP接続のsystem cron化で恒久化する（spec: `docs/superpowers/specs/2026-12-15-zenn-metrics-cdp-collect-design.md`）

**Architecture:** WSLのsystem cronが毎日8:23にラッパ→python本体を実行。本体はCDP到達チェック→（不可なら）Windows Chromeをpowershell.exe interopで都度起動→playwright `connect_over_cdp`で`zenn.dev/dashboard/stats`を取得→抽出検証→`metrics.jsonl`追記→記録PIDのみChrome終了。Cookie移植はしない（ブラウジングはWindows Chrome内で完結）。

**Tech Stack:** Python 3 + playwright sync API（`connect_over_cdp`）・Windows Chrome（専用プロファイル）・netsh portproxy 9444→9445・bashラッパ（flock+当日スタンプ）・system crontab

**制約（ふくけい待ちゲート）:**
- Task 1の管理者実行はふくけいが実施する（CCはコマンドを提示するのみ）
- **Task 2のPhase0実験がFAILした場合、Task 3以降は実施しない**（spec §4・設計白紙に戻す）

**既存コードの再利用（DRY）:** `scripts/repost_collect_metrics.py` の `zenn_collect(page)`（抽出JS）と `append_rows(platform, rows)`（重複排除付き追記・`OUT`パス）を import して流用する。新規に書かない。

---

### Task 1: portproxy再適用バッチ+ふくけい管理者実行（ゲート）

**Files:**
- Create: `scripts/win/setup_zenn_portproxy.bat`

- [ ] **Step 1: バッチスクリプトを作成**

```bat
@echo off
REM zenn-metrics CDP収集用 portproxy 設定（管理者権限で実行すること）
REM 再適用可能（冪等）・spec: docs/superpowers/specs/2026-12-15-zenn-metrics-cdp-collect-design.md

REM 既存の同ポート設定を削除してから再登録（冪等化）
netsh interface portproxy delete v4tov4 listenport=9444 listenaddress=0.0.0.0 >nul 2>&1
netsh interface portproxy add v4tov4 listenport=9444 listenaddress=0.0.0.0 connectport=9445 connectaddress=127.0.0.1

REM ファイアウォール: WSLサブネット（172.16.0.0/12）からTCP 9444のみ許可
netsh advfirewall firewall delete rule name="WSL-zenn-cdp" >nul 2>&1
netsh advfirewall firewall add rule name="WSL-zenn-cdp" dir=in action=allow protocol=TCP localport=9444 remoteip=172.16.0.0/12

netsh interface portproxy show all
echo.
echo === 設定完了。この画面の portproxy 一覧を記録してください ===
pause
```

- [ ] **Step 2: ふくけいに管理者実行を依頼**

依頼文: 「`scripts/win/setup_zenn_portproxy.bat` を右クリック→管理者として実行してください（portproxy 9444→9445とファイアウォール規則を設定します・数秒で終わります）」

- [ ] **Step 3: 設定の永続性を実測**

Run（WSL側）: `powershell.exe -NoProfile -Command "netsh interface portproxy show all"` から `9444` 行の存在を確認
Expected: `0.0.0.0:9444 → 127.0.0.1:9445` の1行が出力される
※ Windows再起動後の再確認はPhase0観察期間に1回実施する（spec §4⑤）

---

### Task 2: Phase0単体実験（最優先昇格条件・FAIL時は中止）

**Files:**
- Create: `scripts/phase0_cdp_probe.py`

- [ ] **Step 1: probeスクリプトを作成**

```python
#!/usr/bin/env python3
"""Phase0単体実験: CDP経由でWindows ChromeからZenn dashboardを取得できるか判定する。

使い方: python3 scripts/phase0_cdp_probe.py
出力: 判定JSON（stdout）・exit 0=PASS / 1=FAIL / 2=接続不可
合格条件（spec §4）: HTTP 200・ログイン済み・title/views欠落0
"""
import json
import sys
import urllib.request

from playwright.sync_api import sync_playwright

CDP_URL = "http://127.0.0.1:9444"
sys.path.insert(0, "scripts")
from repost_collect_metrics import zenn_collect  # 既存抽出JSを流用


def main() -> int:
    try:
        with urllib.request.urlopen(f"{CDP_URL}/json/version", timeout=5) as r:
            version = json.loads(r.read())
        print(f"CDP到達OK: {version.get('Browser', '?')}")
    except Exception as e:
        print(json.dumps({"verdict": "UNREACHABLE", "reason": str(e)}))
        return 2

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP_URL)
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
        invalid = [r for r in rows if not r.get("slug") or not r.get("title") or r.get("views") is None]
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
```

- [ ] **Step 2: Windows Chromeを専用プロファイル+CDPポートで起動**

Run（WSL側）:
```bash
powershell.exe -NoProfile -Command "Start-Process chrome -ArgumentList '--user-data-dir=C:\Users\yn441\AppData\Local\zenn-metrics-profile','--remote-debugging-port=9445','--no-first-run' -PassThru | Select-Object -ExpandProperty Id"
```
Expected: PID（数値）が出力される

- [ ] **Step 3: probeを実行**

Run: `cd ~/projects/zenn && python3 scripts/phase0_cdp_probe.py; echo "PROBE_EXIT=$?"`
Expected（合格）: `{"verdict": "PASS", "status": 200, "rows": N, "invalid": 0}` + `PROBE_EXIT=0`
Expected（接続不可）: `PROBE_EXIT=2` → Task 1の設定を再確認してStep 2-3を再試行（1回のみ）

- [ ] **Step 4: Chromeを終了（検証済みPID方式の事前確認を兼ねる）**

Run（WSL側・Step 2で出たPIDに置換）:
```bash
powershell.exe -NoProfile -Command "Stop-Process -Id <PID> -Force -ErrorAction SilentlyContinue; Start-Sleep 2; if (Get-Process -Id <PID> -ErrorAction SilentlyContinue) { 'REMAINS' } else { 'TERMINATED' }"
```
Expected: `TERMINATED`

- [ ] **Step 5: 判定を記録**

- PASS → SSOT正典（`01_DECISIONS/zenn/`）にPhase0合格記録を書いてTask 3へ（ssot-recordスキル経由）
- FAIL → 設計白紙に戻す: IP差仮説のfalsification更新〔「CDP接続でも拒否される」実測〕+次手（mirrored networking IPv6対応後再挑戦）を正典に記録して**本プランを中止**

---

### Task 3: 純関数のテスト（抽出検証・ログイン判定）

**Files:**
- Create: `tests/test_zenn_cdp_collect.py`
- Create（Task 4で実装）: `scripts/repost_zenn_cdp_collect.py`

- [ ] **Step 1: 失敗するテストを書く**

```python
"""repost_zenn_cdp_collect の純関数テスト（CDP接続・Chrome起動は対象外）。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from repost_zenn_cdp_collect import is_login_redirect, validate_rows


def test_validate_rows_pass():
    rows = [{"slug": "abc", "title": "記事", "views": 10}]
    assert validate_rows(rows) == []


def test_validate_rows_missing_views():
    rows = [{"slug": "abc", "title": "記事", "views": None}]
    assert len(validate_rows(rows)) == 1


def test_validate_rows_missing_title():
    rows = [{"slug": "abc", "title": "", "views": 5}]
    assert len(validate_rows(rows)) == 1


def test_login_redirect_detects_enter():
    assert is_login_redirect("https://zenn.dev/enter?redirect=1") is True


def test_login_redirect_normal():
    assert is_login_redirect("https://zenn.dev/dashboard/stats") is False
```

- [ ] **Step 2: テストが失敗することを確認**

Run: `cd ~/projects/zenn && python3 -m pytest tests/test_zenn_cdp_collect.py -v 2>&1 | tail -5`
Expected: FAIL（`ModuleNotFoundError` or `ImportError`）

---

### Task 4: 本体スクリプト実装

**Files:**
- Create: `scripts/repost_zenn_cdp_collect.py`
- Test: `tests/test_zenn_cdp_collect.py`（Task 3で作成）

- [ ] **Step 1: 本体を実装**

```python
#!/usr/bin/env python3
"""Zenn側日次収集: Windows Chrome+CDP接続でダッシュボードを取得してmetrics.jsonlに追記する。

使い方: python3 scripts/repost_zenn_cdp_collect.py [--dry-run]
終了コード: 0=成功 / 1=収集または検証失敗 / 2=CDP接続不可
spec: docs/superpowers/specs/2026-12-15-zenn-metrics-cdp-collect-design.md
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repost_collect_metrics import OUT, append_rows, zenn_collect

CDP_URL = "http://127.0.0.1:9444"
CHROME_PROFILE = r"C:\Users\yn441\AppData\Local\zenn-metrics-profile"
PID_FILE = Path.home() / ".cache" / "repost-metrics" / "zenn-chrome.pid"
LAUNCH_WAIT_SEC = 20
LAUNCH_RETRY = 5


def is_login_redirect(url: str) -> bool:
    """ZennのログインURL（/enter・/sign_in）への遷移を検知する。"""
    return "/enter" in url or "/sign_in" in url


def validate_rows(rows: list[dict]) -> list[dict]:
    """title/views欠落の行を返す（空なら合格・2026-11-22 title=null事故の恒久策）。"""
    return [r for r in rows if not r.get("slug") or not r.get("title") or r.get("views") is None]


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


def cdp_reachable() -> bool:
    """CDPポート到達チェック。"""
    try:
        with urllib.request.urlopen(f"{CDP_URL}/json/version", timeout=5):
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
            ["powershell.exe", "-NoProfile", "-Command", cmd],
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
        ["powershell.exe", "-NoProfile", "-Command",
         f"Stop-Process -Id {pid} -Force -ErrorAction SilentlyContinue"],
        capture_output=True, timeout=30,
    )
    time.sleep(2)
    check = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command",
         f"if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ 'REMAINS' }} else {{ 'TERMINATED' }}"],
        capture_output=True, text=True, timeout=30,
    ).stdout.strip()
    if check == "TERMINATED":
        return True
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", f"taskkill /PID {pid} /F"],
        capture_output=True, timeout=30,
    )
    return False


def collect() -> list[dict]:
    """CDP接続してZenn dashboardの記事別ビューを抽出する。"""
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP_URL)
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
            btn.first.click()
            page.wait_for_timeout(2000)
        rows = zenn_collect(page)
        browser.close()
        return rows


def main() -> int:
    pid = None
    try:
        if not cdp_reachable():
            pid = launch_chrome()
            if pid is None:
                notify_discord("[zenn-metrics] Windows Chrome起動失敗（portproxy/プロファイル要確認）")
                return 2
            for _ in range(LAUNCH_RETRY):
                if cdp_reachable():
                    break
                time.sleep(LAUNCH_WAIT_SEC / LAUNCH_RETRY)
            else:
                notify_discord("[zenn-metrics] CDP到達不可（Chrome起動したが9444に届かない・portproxy要確認）")
                return 2
        rows = collect()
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
```

- [ ] **Step 2: テストが通ることを確認**

Run: `cd ~/projects/zenn && python3 -m pytest tests/test_zenn_cdp_collect.py -v 2>&1 | tail -8`
Expected: 5 passed

- [ ] **Step 3: import整合を機械確認**

Run: `cd ~/projects/zenn && python3 -c "import sys; sys.path.insert(0,'scripts'); import repost_zenn_cdp_collect as m; print(m.OUT, m.append_rows, m.zenn_collect)"`
Expected: 3つのオブジェクトが表示される（`repost_collect_metrics`からの再輸出確認）

- [ ] **Step 4: commit**

```bash
cd ~/projects/zenn
git add scripts/repost_zenn_cdp_collect.py scripts/phase0_cdp_probe.py tests/test_zenn_cdp_collect.py
git commit -m "feat: zenn-metrics CDP方式収集スクリプト（Windows Chrome+portproxy経由・PID管理付き）"
```

---

### Task 5: ラッパスクリプト

**Files:**
- Create: `~/bin/repost-zenn-cdp-collect.sh`（非git管理・手動バックアップ対象）

- [ ] **Step 1: ラッパを作成（note側同型・flock+当日スタンプ+専用ログ）**

```bash
#!/bin/bash
# zenn-metrics CDP収集ラッパー（flock+当日スタンプ+実行ログ）
# 形態A（スクリプト1本完結・cron-setup規定路線）・note側repost-metrics-collect.sh同型
# ログ: ~/.cache/repost-zenn-cdp/watch.jsonl（1行/回・専用ファイル）
set -u

LOCK=/tmp/repost-zenn-cdp-collect.lock
STAMP_DIR="$HOME/.cache/repost-zenn-cdp"
LOG="$STAMP_DIR/watch.jsonl"
TODAY="$(date +%F)"

exec 9>"$LOCK"
if ! flock -n 9; then
  echo "skip: 他プロセス実行中（flock競合）"
  exit 3
fi

if [ -f "$STAMP_DIR/last-success-date" ] && [ "$(cat "$STAMP_DIR/last-success-date" 2>/dev/null)" = "$TODAY" ]; then
  echo "skip: 当日実行済み（$TODAY）"
  exit 3
fi

mkdir -p "$STAMP_DIR"
cd "$HOME/projects/zenn" || { echo "fail: cd失敗"; exit 1; }

set -a; source "$HOME/.secrets.env" 2>/dev/null; set +a
python3 scripts/repost_zenn_cdp_collect.py > /tmp/repost-zenn-cdp-stdout.log 2>&1
RC=$?
TS="$(date '+%F %T')"

echo "{\"ts\":\"$TS\",\"date\":\"$TODAY\",\"exit\":$RC,\"mode\":\"zenn-cdp\"}" >> "$LOG"

if [ "$RC" = "0" ]; then
  date +%F > "$STAMP_DIR/last-success-date"
  echo "done: zenn収集成功（rc=0・$(tail -1 /tmp/repost-zenn-cdp-stdout.log 2>/dev/null)）"
else
  echo "fail: rc=$RC（詳細は /tmp/repost-zenn-cdp-stdout.log）"
fi
exit "$RC"
```

- [ ] **Step 2: 実行ビットを付与**

Run: `chmod +x ~/bin/repost-zenn-cdp-collect.sh`
Expected: エラーなし

---

### Task 6: crontab登録

**Files:**
- Modify: system crontab（`crontab -e`・~/binは非git管理のため登録確認が必須）

- [ ] **Step 1: cron行を登録**

Run: `crontab -l | grep -q repost-zenn-cdp || (crontab -l; echo '23 8 * * * /bin/bash ~/bin/repost-zenn-cdp-collect.sh >> ~/.cache/repost-zenn-cdp/cron.log 2>&1') | crontab -`
Expected: エラーなし

- [ ] **Step 2: 登録を確認**

Run: `crontab -l | grep repost-zenn-cdp`
Expected: `23 8 * * * /bin/bash ~/bin/repost-zenn-cdp-collect.sh >> ~/.cache/repost-zenn-cdp/cron.log 2>&1`

- [ ] **Step 3: 自動化.mdへ追記（SSOT記録はssot-recordスキル経由で実施）**

Cron表に1行追加: `| `23 8 * * *` | `~/bin/repost-zenn-cdp-collect.sh` | active（2026-12-15新設） | **転載ドリップ効果測定のZenn側日次収集（CDP方式）**。Windows Chrome（専用プロファイル）を都度起動→portproxy 9444→9445経由CDP接続→dashboard/stats取得→metrics.jsonl追記→Chrome終了。排他=flock+当日スタンプ（EXIT=3 skip）・ログ=~/.cache/repost-zenn-cdp/watch.jsonl・spec=~/projects/zenn/docs/superpowers/specs/2026-12-15-zenn-metrics-cdp-collect-design.md |`

---

### Task 7: 検証計画実施（spec §8の6ケース）

- [ ] **Step 1: 正常系dry-run（Chrome起動→収集→終了の全経路）**

Run: `bash ~/bin/repost-zenn-cdp-collect.sh; echo "EXIT=$?"`
Expected: `done: zenn収集成功（rc=0...）` + `EXIT=0` + `~/.cache/repost-zenn-cdp/watch.jsonl` に1行
確認: `tail -1 ~/projects/zenn/repost-metrics/metrics.jsonl` に `platform:zenn` 行があること

- [ ] **Step 2: Chrome終了の実測確認**

Run: `powershell.exe -NoProfile -Command "Get-Process chrome -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*zenn-metrics-profile*' } | Measure-Object | Select-Object -ExpandProperty Count"`
Expected: `0`
※ 実Chrome（既定プロファイル）が稼働中でも専用プロファイル分が0であること

- [ ] **Step 3: 異常系・排他（同日2回目）**

Run: `bash ~/bin/repost-zenn-cdp-collect.sh; echo "EXIT=$?"`
Expected: `skip: 当日実行済み` + `EXIT=3`

- [ ] **Step 4: 異常系・Chrome残置（kill前停止を模擬）**

Run: Chrome起動のみ行い（Task 2 Step 2コマンド）、PIDファイルを書き換えた状態で `python3 -c` で `kill_chrome(誤PID)` を実行してREMAINS→通知経路を確認後、正しいPIDで手動終了
Expected: Discord通知が飛ぶ（`Chrome終了確認失敗`）またはREMAINS確認

- [ ] **Step 5: 復旧フロー確認（login検知はログイン切れ実発火待ち・ここでは通知文言の確認のみ）**

Run: `grep -n "手動ログイン" scripts/repost_zenn_cdp_collect.py`
Expected: `notify_discord` の文言1行が表示される
※ 実際のログイン切れは観察期間中の実発火で確認する（fail条件: 月3回以上=恒久性違反）

- [ ] **Step 6: 検証結果をSSOT記録**

ssot-recordスキルで `01_DECISIONS/zenn/2026-12-15_CDP方式収集実装完遂.md` を作成（検証6ケースの実測値込み）

---

### Task 8: id=37停止と観察期間開始（数値昇格条件はspec §9）

- [ ] **Step 1: id=37のdurable cronを停止**（削除は保留・二重書込回避）

CronListでid=37該当cronを特定→CronDeleteで停止（durable cronの操作はCCセッションが必要）。※ 本タスクはcron-setup台帳と自動化.mdに「停止（退役条件達成時に削除）」と記録する

- [ ] **Step 2: 観察期間の判定コマンドを記録**

昇格判定（7日後に実施）: `grep '"platform": "zenn"' ~/projects/zenn/repost-metrics/metrics.jsonl | tail -7` で直近7日分行が連続し、`jq` 件数≥既存zenn slug数であること
※ 判定日のdurable one-shot cronを発行する（CronCreate・2026-12-23 08:40発火・promptに判定コマンド+基準+正典リンクを冪等に書く）

- [ ] **Step 3: 自動化.md更新+SSOT記録+commit**

自動化.md Cron表のid=37行に「停止（2026-12-15・退役条件達成後に削除）」を追記し、ssot-recordで記録。zenn repoの実装commitをpush

---

## Self-Review結果

- **spec coverage**: §4→Task 2・§5→Task 4/5・§6→Task 1/6・§7→Task 4（コード内）・§8→Task 7・§9→Task 8・§10→Task 4（通知文言+fail条件はcron-setup台帳とSSOT記録で管理）・§11→Task 6 Step 3・§12→全体順序。✅ 全節にタスク対応
- **placeholder scan**: TBD/TODOなし・全コードステップに実コード記載済み
- **type consistency**: `validate_rows` / `is_login_redirect` はTask 3テストとTask 4実装で同一シグネチャ・`append_rows`/`zenn_collect`/`OUT`は既存 `repost_collect_metrics.py` からの実import（再輸出確認をTask 4 Step 3で実施）✅
