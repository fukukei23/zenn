"""repost_zenn_cdp_collect の純関数テスト（CDP接続・Chrome起動は対象外）。"""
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
