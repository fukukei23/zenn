#!/usr/bin/env python3
"""note空下書きの削除（エディタの…メニュー→削除→確認ダイアログ）。

対象は既知のテスト残骸IDのみ。各ステップでメニュー文言を実測ログに出し、
「削除」系テキスト以外は押さない。
"""
import sys
import time

from playwright.sync_api import sync_playwright

PROFILE = "/home/yn4416/.local/share/ms-playwright-note-f9ec"
DRAFT_IDS = sys.argv[1:] or ["necd72fff3ffd", "ndfda445f0c00", "n8cf7a38db622"]


def log(msg: str) -> None:
    print(f"[note-del {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def main() -> int:
    deleted, skipped = [], []
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            PROFILE, headless=False, viewport={"width": 1280, "height": 900}
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        for did in DRAFT_IDS:
            url = f"https://editor.note.com/notes/{did}/edit/"
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_selector('div.ProseMirror[contenteditable="true"]', timeout=20000)
                page.wait_for_timeout(2000)
                # 本文が空であることを確認（保護: 空でなければスキップ）
                body_len = page.evaluate(
                    "document.querySelector('div.ProseMirror').innerText.trim().length"
                )
                title_val = page.evaluate(
                    "(document.querySelector('textarea[placeholder=\"記事タイトル\"]')||{}).value || ''"
                )
                if body_len > 0 or title_val:
                    log(f"{did}: 本文{body_len}文字/タイトル「{title_val}」→ 空でないためスキップ")
                    skipped.append(did)
                    continue
                # …メニューを開く（候補セレクタを順に試行）
                opened = False
                for sel in ['text=⋯', 'text=...', 'button[aria-label*="その他"]']:
                    try:
                        loc = page.locator(sel).first
                        if loc.count() > 0:
                            loc.click(timeout=5000)
                            opened = True
                            break
                    except Exception:
                        continue
                if not opened:
                    raise RuntimeError("メニューボタンが見つからず")
                page.wait_for_timeout(1500)
                items = page.evaluate(
                    """() => [...document.querySelectorAll('[role="menuitem"], li, button')]
                        .map(e => e.innerText.trim()).filter(t => t && t.length < 20)"""
                )
                log(f"{did}: メニュー項目 {items}")
                del_btn = page.get_by_text("削除", exact=False).first
                del_btn.click()
                page.wait_for_timeout(1500)
                # 確認ダイアログ（削除する/削除ボタン）
                page.screenshot(path=f"/tmp/note-del-{did}.png")
                confirm = page.locator('button:has-text("削除する"), button:has-text("削除")').last
                confirm.click()
                page.wait_for_timeout(3000)
                log(f"{did}: 削除実行（最終URL: {page.url}）")
                deleted.append(did)
            except Exception as e:
                log(f"{did}: 失敗 {type(e).__name__}: {str(e)[:80]}（スクショ /tmp/note-del-{did}.png）")
                try:
                    page.screenshot(path=f"/tmp/note-del-{did}.png")
                except Exception:
                    pass
                skipped.append(did)
        ctx.close()
    log(f"完了: 削除{deleted} / スキップ{skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
