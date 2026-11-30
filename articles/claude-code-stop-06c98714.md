---
title: "Claude Code自動実行を安定させる題庫設計：偏り防止からSTOP復旧まで"
emoji: "🗂️"
type: "tech"
topics: ["claude-code", "python", "automation"]
published: false
---

## はじめに

Claude Codeを夜間に無人実行していると、ある朝ログを確認したら**5晩連続でSTOPしたまま**だった——。原因を調べると、渡していたお題（タスク）のプール、いわゆる「題庫」が枯渇していました。無人実行は「やることが尽きた」時点で何もできず停止します。

この記事では、私がNexusCoreという自動化リポジトリで実践している題庫の設計を紹介します。具体的には次の3点です。

1. 題庫の枯渇への対処（15件補充の実例）
2. カテゴリ偏りの防止（均衡抽出）
3. 実行STOPの原因を追える証跡の残し方

地味な仕組みですが、無人運用の安定性はここでほぼ決まります。

## 運用でぶつかった3つの課題

### 課題1: 題庫の枯渇

無人実行では「消化できるお題の総数」が実行日数の上限になります。私の環境ではお題を消化し尽くした結果、ある週に5晩連続でSTOPし続けました。対策として無人向けのお題を**15件まとめて補充**し、翌晩から実行を復旧させました。

ここで学んだのは「枯渇してから補充」では遅いということです。STOPした晩ぶんの機会損失は戻りません。現在は**残数がしきい値（残5件）を下回ったら次の15件を仕込む**ルールに切り替えています。

### 課題2: カテゴリの偏り

お題を単純なランダムで選ぶと、気づけば「実装系ばかり消化されて、ドキュメント整備がいつまでも残る」偏りが起きます。そこで、カテゴリごとの残数を見て**最も余っているカテゴリから選ぶ均衡抽出**を導入しました。

### 課題3: STOPの原因が追えない

「いつ・どのお題を消化したか」の記録がないと、STOPの原因が枯渄なのか実行エラーなのか切り分けられません。実行のたびに証跡を残す構造にしました（後述）。

## 題庫の設計：YAML＋均衡抽出＋消化記録

### 題庫はYAML 1ファイルで管理

カテゴリをキーに、お題をチェックボックス付きで並べるだけのシンプルな構造です。

```yaml
# /path/to/topics.yaml
bugfix:
  - "[ ] logging関数がdict以外を受け取るとクラッシュする問題を直す"
  - "[x] パス正規化の重複処理をまとめる"
refactor:
  - "[ ] 使用されなくなった分岐を削除する"
docs:
  - "[ ] セットアップ手順をREADMEに追記する"
  - "[x] 変更履歴に最近の修正を追記する"
```

`[ ]` が未消化、`[x]` が消化済みです。YAML単体で状態を表現できるのでdiffが見やすく、git管理すれば「いつどのrunが消化したか」も履歴から追えます。

### 選題から証跡記録までのPython実装

均衡抽出でお題を選び、実行成功を確認してから `[x]` 化し、実行ログに追記するまでの一連の流れです。

```python
import random
from datetime import datetime, timezone
from pathlib import Path

import yaml

TOPICS_PATH = Path("/path/to/topics.yaml")
RUN_LOG_PATH = Path("/path/to/run_log.md")


def load_topics() -> dict[str, list[str]]:
    """題庫（YAML）を読み込む"""
    with TOPICS_PATH.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def pick_balanced(topics: dict[str, list[str]]) -> tuple[str, int, str]:
    """残数が最も多いカテゴリから未消化のお題を1件選ぶ（均衡抽出）"""
    pending = {
        cat: [i for i, item in enumerate(items) if item.startswith("[ ]")]
        for cat, items in topics.items()
    }
    pending = {cat: idxs for cat, idxs in pending.items() if idxs}
    if not pending:
        # 枯渇したら明示的にエラーにして、補充を促す
        raise RuntimeError("題庫が枯渇しました。お題を補充してください")

    cat = max(pending, key=lambda c: len(pending[c]))  # 残数最大のカテゴリ
    idx = random.choice(pending[cat])
    return cat, idx, topics[cat][idx]


def mark_done(topics: dict[str, list[str]], cat: str, idx: int) -> None:
    """選んだお題を [x] に書き換えてYAMLへ保存"""
    topics[cat][idx] = "[x]" + topics[cat][idx][3:]
    with TOPICS_PATH.open("w", encoding="utf-8") as f:
        yaml.safe_dump(topics, f, allow_unicode=True, sort_keys=False)


def append_run_log(cat: str, item: str) -> None:
    """実行の証跡をログに1行追記する"""
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    line = f"- {ts} | {cat} | {item[3:].strip()}\n"
    with RUN_LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(line)


if __name__ == "__main__":
    topics = load_topics()
    cat, idx, item = pick_balanced(topics)
    print(f"選題: [{cat}] {item[3:].strip()}")

    # --- ここで選んだお題を Claude Code に渡して実行する ---
    # exit_code = run_claude_code(task=item[3:].strip())
    # 実行成功を確認してから:
    # mark_done(topics, cat, idx)
    # append_run_log(cat, item)
```

ポイントは2つです。

- **`pick_balanced` で偏りを防ぐ**：カテゴリごとの未消化件数を数え、残数が最大のカテゴリから選びます。これだけで「docsカテゴリだけ永遠に残る」現象を防げます。
- **`[x]` 化は実行成功の後**：実行前に `[x]` にしてしまうと、失敗したお題が「消化済み」として失われます。成功確認後に書き戻すのが安全です。

## 証跡を残すとSTOPの調査が早くなる

`append_run_log` の1行ログには「タイムスタンプ・カテゴリ・お題」が入ります。さらに実ログにはコミットハッシュも併記しています。これがあると、STOPしていた晩のログを眺めるだけで「最後に成功したのはいつ・何で、その次が枯渇だった」と即座に特定できます。

もう1つの工夫が、消化コミットへの注記です。実際