---
title: "Android記録の由来を消さない：origin追加とchecksum契約の非破壊DB移行"
emoji: "🗄️"
type: "tech"
topics: ["Android", "Kotlin", "データベース", "マイグレーション"]
published: false
---

## はじめに

自作の睡眠記録Androidアプリに、夜間の充電を検知して自動でセッションを記録する「自動記録」機能を追加しました。しかしここで1つ困ることがあります。**「この行はアプリが自動で作ったものか、自分が手動で取り込んだものか」が、DB上では区別できない**のです。

自動記録の精度検証、手動取り込みの取りこぼし検出、画面の状態バッジ表示——どれも「由来」を区別できて初めて正確になります。実際、別端末の手動分を丸ごと取りこぼす事故が起きた際、由来の区別があれば検知をもっと早くできたはずでした。

そこで `sleep_sessions` と `native_sessions` の2テーブルに `origin` 列を追加するDB移行を行い、Kotlin・Python・TypeScriptの3層で契約を結びました。この記事では「既存行を1行も消さない列追加」と「移行が効いたことを機械的に保証するchecksum契約」を解説します。

## なぜ「由来」をデータに刻むのか

取った方針はシンプルです。`origin` は `'auto' | 'manual'` の**2値だけ**を持つ列にする。集計・デバッグ・UIで必要な粒度は今のところそれで十分で、早く拡張するより小さく固める方が移行も安全です。

鍵になるのが**既存行の意味論**です。自動記録機能は今回の移行より後にしか動いていない。つまりv1時代の行はすべて手動運用で作られた記録です。だからこそ既定値を `'manual'` にすれば、既存行に対して嘘をつかずに由来を与えられます。逆に既定値を `'auto'` にすると、存在しないはずの「自動記録」が過去分針で量産され、精度の統計が汚染されます。

## Kotlin側：ALTER TABLE ADD COLUMN で既存行を1行も消さない

`native_sessions` は端末上のSQLiteで、`SQLiteOpenHelper` で管理しています。v1では `onCreate` しか存在しない、つまりマイグレーション未実装の状態でした。DBバージョンを2に上げ、`onUpgrade` を初めて実装します。

移行の本体はこの1行です。

```kotlin
override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
    if (oldVersion < 2) {
        // 既存行は DEFAULT 'manual' で埋まる。1行も消えない
        db.execSQL(
            "ALTER TABLE native_sessions " +
                "ADD COLUMN origin TEXT NOT NULL DEFAULT 'manual'"
        )
    }
}
```

イメージとしては、表計算シートの右端に列を足すだけ。`DROP TABLE` して作り直すアプローチはユーザーの数ヶ月分の記録を消すので論外です。

ここでSQLiteの興味深い制約が働きます。`ADD COLUMN` で `NOT NULL` を付ける場合は `DEFAULT` が必須——既存行に入れる値がないと列を足せないからです。つまりSQLiteが「既存行をどう扱うか」を強制的に考えさせてくれます。結果、`DEFAULT 'manual'` という意味論的な正解が自然に導かれました。

一点だけ注意。`onCreate` 側のCREATE文にも同じ `origin` 列を足しておきます。新規インストールとアップグレードで同じスキーマに着地させないと、`oldVersion` チェックの冪等性が崩れます。

## checksum契約：「移行したつもり」を機械的に弾く

`sleep_sessions` 側のv6移行は解析パイプライン(Python)で行いました。ここでの教訓は、**「移行スクリプトを実行した」と「移行が効いた」は別物**だということです。ALTERを投げて満足していると、構文の揺れや適用先の勘違いで、気づけば「移行したつもり」のまま動き続けます。

そこで、実際のテーブル定義からchecksumを計算して期待値と突き合わせる契約を入れました。

```python
import hashlib
import sqlite3

EXPECTED_V6 = "1f0a3b9c4d21"  # v6適用後の実測値を固定

def schema_checksum(conn: sqlite3.Connection) -> str:
    """CREATE文を正規化して短縮ハッシュを返す"""
    sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'sleep_sessions'"
    ).fetchone()[0]
    normalized = " ".join(sql.split()).lower()
    return hashlib.sha256(normalized.encode()).hexdigest()[:12]

def migrate_to_v6(conn: sqlite3.Connection) -> None:
    # 1. 非破壊