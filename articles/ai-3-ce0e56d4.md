---
title: 【AI開発】ポートフォリオのハルシネーションを検出する話：3リポを実測値で同期
emoji: 🔍
type: tech
topics:
  - python
  - ai
  - ci
published: false
---

## はじめに

公務員からITへの転職を決め、ポートフォリオサイトをLLMに手伝わせながら高速で更新していた時期がありました。ところがある日、自分のポートフォリオを読み返すと、**経験したことのない経歴**、**使ったことのない技術名**、そして**実際の数と合わない数字**が混入していることに気づきました。典型的なハルシネーション（もっともらしい嘘）です。

本記事では、被害の整理から、3つのリポジトリ（以下「3リポ」）の記述を実測値へ戻した修正、そしてPythonの検査器とCIで再発を防ぐまでの記録を共有します。

## 1. 何が起きたか：急いだ修正が嘘を量産した

振り返ると原因はシンプルでした。別のLLMに意見をもらい→複数LLMの感想をまとめ→スキルマップの評価を改善する、という流れで短時間に修正を重ねた際、**正典（数値の一次情報）を都度確認していなかった**のです。

実際に混入していた例を挙げます。

- 運用中のエージェントプロジェクトの期間が「3ヶ月」→ READMEの運用開始日から計算すると実際は**約5ヶ月**
- 「8プロバイダー実運用」という記述 → 実際にはそこまで検証していない
- 使っていないLLMの名前が技術名として載っていた
- ガイドの冊数「60冊」→ Markdownを数えると**49冊＋別リポの12タイトル**で、ガイドのハブは50冊→**49冊**

根本原因は、ポートフォリオの設計書（構成の意図・評価基準・書いてはいけない表現）がどこにも存在しなかったことです。正典なしでAIに修正させ続けると、もっともらしい嘘がどんどん蓄積します。

## 2. 対策の核：正典を1つ決め、3リポの役割を固定する

まず設計書をドキュメント管理用のリポジトリ（SSOT：Single Source of Truth）に新設し、3リポの役割分担を決めました。

| リポ | 役割 | 具体例 |
|---|---|---|
| 実プロジェクトのリポ | 一次情報（実測値） | READMEの運用開始日、Markdownの実ファイル数 |
| SSOTリポ | 正典 | 設計書、数値マスター、禁止表現リスト |
| ポートフォリオ（GitHub Pages） | 表示 | HTML上のカード数・冊数の記載 |

データの流れは一方通行にします。

**実測値（README・ディレクトリ）→ SSOTの設計書 → ポートフォリオの表示**

いわゆる数値の1ソース化です。ただし表示側に数値を直書きする以上、実測と必ず突き合わせる仕組みが必要になります。それが次の検査器です。

## 3. Python検査器：数値と禁止表現を機械で照合する

やることは次の3つです。

1. ディレクトリのMarkdownを実際に数えて、表示側のカード数と照合
2. 記載数値と実測値の差分を検出
3. 設計書の「禁止表現」に引っかかる文言をスキャン

```python
import re
from pathlib import Path

# 禁止表現は本来は設計書（正典）から読み込む。ここでは簡略化して直書き
BANNED = ["8プロバイダー実運用", "3ヶ月運用"]

def count_guides(guide_dir: Path) -> int:
    """Markdownの実ファイル数を数える（一次情報）"""
    return sum(1 for p in guide_dir.glob("**/*.md"))

def stated_number(text: str, label: str) -> int | None:
    """表示側（HTML/README）に書かれた数値を取り出す"""
    m = re.search(rf"{label}[：:]*\s*(\d+)\s*(?:冊|件)", text)
    return int(m.group(1)) if m else None

def find_banned(text: str) -> list[str]:
    """事実でないと確定済みの文言を見つける"""
    return [w for w in BANNED if w in text]

def main() -> int:
    issues = []
    # パスは自分のリポジトリ構成に合わせて変更してください
    actual = count_guides(Path("guides"))
    for target in ("portfolio.html", "README.md"):
        text = Path(target).read_text(encoding="utf-8")
        stated = stated_number(text, "ガイド")
        if stated is not None and stated != actual:
            issues.append(f"[{target}] 記載{stated}冊 vs 実測{actual}冊")
        for hit in find_banned(text):
            issues.append(f"[{target}] 禁止表現を検出: {hit}")

    for msg in issues:
        print("❌", msg)
    return 1 if issues else 0  # 非ゼ