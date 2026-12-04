---
title: "Claude Code公式490ページの管理術：重複検出・検索索引・Skill目次を自動化"
emoji: "📚"
type: "tech"
topics: ["claude-code", "python", "技術文書"]
published: false
---

## はじめに

Claude Codeの公式ドキュメントは、CLI設定からHooks、Skills、MCPまで非常に幅広い情報を含んでいます。筆者はこの学習のために、公式ドキュメントを章ごとに要約した「Claude Codeガイド」を自分のリポジトリで運用しています。構成はシンプルで、`source/`にMarkdownの要約を置き、`convert.py`でGitHub Pages向けのHTMLに変換して`docs/`へ出力するパイプラインです。

執筆時点で要約は27章に達し、参照している公式ドキュメントの索引は490ページ分になりました。素朴に追記型で運用していると、次の3つの問題が必ず起きます。

1. **章の重複** — 書いているうちに「用語集」が2つできる
2. **検索できない** — 「あの設定、どの章に書いたっけ？」が解決できない
3. **目次の陳腐化** — READMEの目次が章追加に追いつかない

実際、筆者のリポジトリでも「用語集が10→11」「公式索引が15→22」という重複整理のコミットを打つはめになりました。この記事では、その整理をPythonで半自動化した方法を初心者向けに解説します。

## 1. Markdownの見出し解析で重複章を検出する

まず基本からです。Markdownでは`#`の数が見出しレベルを表すので、正規表現`^(#+)\s+(.+)$`を**行単位**でマッチさせるだけで、ドキュメントの構造を抽出できます。ここで`re.MULTILINE`フラグを忘れると`^`が本文先頭にしかマッチしない点だけ注意してください（初心者の頃よくハマりました）。

抽出した見出し同士を比較すれば、重複らしき章が見つかります。類似度判定には標準ライブラリ`difflib`の`SequenceMatcher`が便利です。

```python
import re
from difflib import SequenceMatcher
from pathlib import Path

def extract_headings(text: str) -> list[tuple[int, str]]:
    """Markdownから（見出しレベル, タイトル）のリストを抽出する"""
    return [
        (len(hashes), title.strip())
        for hashes, title in re.findall(r"^(#+)\s+(.+)$", text, re.MULTILINE)
    ]

def find_duplicates(docs_dir: str, threshold: float = 0.75):
    sections = []
    for md in Path(docs_dir).glob("*.md"):
        for _, title in extract_headings(md.read_text(encoding="utf-8")):
            sections.append((md.name, title))

    for i in range(len(sections)):
        for j in range(i + 1, len(sections)):
            ratio = SequenceMatcher(
                None, sections[i][1], sections[j][1]
            ).ratio()
            if ratio >= threshold:
                yield sections[i], sections[j], round(ratio, 2)
```

`ratio()`は0〜1の類似度を返します。「用語集」と「用語集（用語まとめ）」なら0.7前後になるので、閾値は0.75付近が実用的でした。

ここで重要なのは、**検出は自動、統合は手動**と切り分けたことです。タイトルが似ていても片方が概要・もう一方がトラブルシューティングというケースがあり、自動マージすると片方の本文を失うリスクがあります。出力されたペアを目視確認してから統合先を決める運用にしています。

## 2. SQLite FTS5で490ページ分の検索索引を作る

次は検索です。490ページ分のテキストから目的の記述を探すのはgrepでもできますが、「設定とhooksの関係」のように複数語での検索になると厳しくなります。そこでSQLiteの**FTS5**を使います。FTS5はSQLite本体に組み込まれた全文検索エンジンで、Pythonの標準ライブラリ`sqlite3`から追加インストールなしで使えます。

```python
import sqlite3
from pathlib import Path

def build_index(md_dir: str, db_path: str = "/path/to/index.db"):
    con = sqlite3.connect(db_path)
    con.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS docs"
        " USING fts5(file, title, body)"
    )
    for md in Path(md_dir).glob("*.md"):
        text = md.read_text(encoding="utf-8")
        # 最初のH1をタイトルとして扱う
        title = text.splitlines()[0].lstrip("# ")
        con.execute(
            "INSERT INTO docs(file, title, body) VALUES (?, ?, ?)",
            (md.name, title, text),
        )
    con.commit()
    return con

con = build_index("/path/to/docs")
# スペース区切りで複数語のAND検索 → rank順に並ぶ
for row in con.execute(
    'SELECT file, title FROM docs WHERE docs MATCH "設定 hooks" ORDER BY rank'
):
    print(row)
```

ポイントは2つです。

- `CREATE VIRTUAL TABLE ... USING fts5`と書くだけで全文検索用テーブルが作れる
- `MATCH`句にスペース区切りで語を並べるとAND検索になり、`ORDER BY rank`で関連度順に並ぶ

490ページ分でも索引作成は数秒、検索は一瞬です。章を追加したらDBを作り直すだけで運用できています（スクリプトが数十行なので毎回フル再構築で十分です）。

## 3. READMEの目次とSkillカタログを自動生成する

最後は目次の問題です。章が27まで増えると、READMEの目次を手で更新するのを忘れます。対策は単純で、第1節の`extract_headings`をそのまま再利用し、章の一覧から目次ブロックを生成してREADMEに差し込むだけです。

同様に、Skill名から章へのリンクを持つ`SKILL_CATALOG`（Skill目次）も自動更新しています。新しい章を追加した際、カタログ側にリンクを書き忘れても「章はあるのに目次から到達できない」状態を、章一覧とカタログの突き合わせで検出できるようになりました。ここでも方針は「検出と下書きは自動、反映は確認してから」で統一しています。

## おわりに

この記事では、巨大化したドキュメントの管理を3つの自動化に分解しました。

1. 重複章の検出（正規表現＋`SequenceMatcher`）
2. 全文検索索引（SQLite FTS5）
3. README目次の自動生成（見出し抽出の再利用）

どれも正規表現とPython標準ライブラリだけで書けており、初心者でも1日で組み上げられる分量です。コードを書くより難しいのは「どこまで自動化するか」の線引きで、筆者は検出は自動・変更の反映は手動という運用に落ち着きました。巨大な要約ドキュメントを運用している方は、まず重複検出から試してみてください。