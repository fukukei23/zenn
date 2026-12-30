---
title: 逐次INSERTを100行バッチ化：Android睡眠データ高速化の全記録
emoji: ⚡
type: tech
topics:
  - python
  - android
  - sql
  - performance
published: false
---

## はじめに

自分が開発しているAndroidアプリ「nemly-app」は、睡眠計測アプリからエクスポートしたCSVを取り込み、pure-logicなPythonライブラリで睡眠ステージを推定する構成で動いています。CSVの解析はPython、画面はExpo/React Native、という組み合わせです。

問題が起きたのは、取り込んだCSVの振幅サンプル（`amplitude_samples`）をSQLiteに書き込む処理でした。実装当初は**1件ずつINSERTする逐次処理**。少ないデータで試しているうちは一瞬で終わるため、誰も疑っていませんでした。

ところが実機で1夜ぶんのデータを取り込むと、最大59,500サンプルに達し、起動時のインポートが30秒のタイムアウトを超えて後続処理が止まる（starvationする）実害が出ました。本記事は、この遅延を検知し、100行単位のバッチINSERTへ改善するまでの記録です。レビューで指摘された3点（COLS削除・fake DB整合性チェック・端数バッチテスト）も含めて解説します。

## 1. 遅延の検知 — タイムアウトは「センサー」として働く

最初に効いたのは、起動時インポートに**30秒のタイムアウトを設定していたこと**でした。ログを見ると、59.5kサンプルの孤立行を処理する部分が毎回30秒を超過し、起動のたびに同じデータで詰まっていることが丸わかりでした。「毎回タイムアウトする」＝「1回も完了できていない」なので、放置すれば永遠に後続処理が走りません。

応急処置としてタイムアウトを30秒→180秒に延ばし、まずstarvationを止めました。ただし遅さ自体は残ります。そこで本丸の逐次INSERTを見直します。

なぜ逐次INSERTが遅いのか。SQLiteは1件のINSERTごとにトランザクションを開始・コミットし、コミットのたびにディスクへのフラッシュが走ります。59,500件 × 1件あたりの同期コストが積み重なると、数十秒は軽く超えてしまいます。つまり**遅いのはループのPythonコードではなく、コミット回数**です。

## 2. 100行バッチ化の実装

改善後のコードがこちらです。`executemany`で100行を束ね、コミットは最後に1回だけ行います。

```python
BATCH_SIZE = 100

def insert_amplitude_samples(conn, rows):
    """変更後: 100行単位でバッチINSERTする"""
    cur = conn.cursor()
    sql = "INSERT INTO amplitude_samples (session_id, ts, amplitude) VALUES (?, ?, ?)"
    for i in range(0, len(rows), BATCH_SIZE):
        cur.executemany(sql, rows[i : i + BATCH_SIZE])
    conn.commit()
```

変更前はこうでした。

```python
def insert_amplitude_samples(conn, rows):
    """変更前: 1件ずつINSERT（コミットは1回だがexecuteが59.5k回）"""
    cur = conn.cursor()
    for session_id, ts, amplitude in rows:
        cur.execute(
            "INSERT INTO amplitude_samples (session_id, ts, amplitude) VALUES (?, ?, ?)",
            (session_id, ts, amplitude),
        )
    conn.commit()
```

ポイントは「全件を1回の`executemany`に投げる」のではなく、**100行ごとに区切る**ことです。理由は3つあります。

- 巨大なスライスを一時作成せずメモリを一定に保てる
- トランザクションを細かく閉じるので、万が一の失敗時の巻き戻し単位が小さい
- 行数が今後10万・100万と増えても動きを変えずにスケールする

この変更でコミット回数は59,500回→595回に減り、起動時のインポートはタイムアウト圏内に収まりました。

## 3. レビューで指摘された3つの改善

バッチ化のPull Requestには、レビューで3つの指摘が入り、すべて採用しました。

**（1）COLS削除**：テーブルの列定義をまとめた`COLS`定数が実装とズレていて、未使用の列が残っていました。「定数がある＝正しい」ではなく、使われない定数は将来の読み手を誤解させるとの指摘で、バッチ化に合わせて削除しました。

**（2）fake DB整合性チェック**：テストではSQLiteの代わりに軽量なfake DBを使っていますが、fakeが緩いと「テストは通るのに本番で件数が合わない」事故が起きます。fakeに届いた行の件数・順序が入力と厳密に一致することを検証するようにしました。

**（3）端数Rowsのテスト**：バッチ化の典型バグは「**最後の端数バッチをこぼす**」ことです。250行なら 100 + 100 + 50 と3回に分かれますが、rangeの書き方をミスすると50行が静かに消えます。テストはこんな形です。

```python
class FakeDB:
    """executemany を記録するだけのfake"""
    def __init__(self):
        self.received = []
        self.batches = []

    def executemany(self, sql, rows):
        self.received.extend(rows)
        self.batches.append(len(rows))

def test_batch_insert_keeps_remainder():
    db = FakeDB()
    rows = [(1, i, 0.5) for i in range(250)]  # 250行 → 100 + 100 + 50

    insert_amplitude_samples(db, rows)

    assert db.batches == [100, 100, 50]   # 端数50も1バッチとして残る
    assert db.received == rows            # 件数も順序も入力と一致（整合性チェック）
```

`db.batches == [100, 100, 50]`の一行が、端数処理の命綱です。100で割り切れる件数（ちょうど200行など）だけをテストすると、このバグは検出できません。

## おわりに

「一件ずつ処理する」実装は、件数が少ないうちは正しく、そして速い。だからこそ問題に気づけません。今回学んだのは次の3点です。

1. **タイムアウトは遅延のセンサー**：起動処理に上限時間を仕掛けておくと、件数増加による劣化を「毎回タイムアウトする」という形で検知できる
2. **遅さの犯人はコミット回数**：逐次INSERTのボトルネックはループではなくディスク同期。バッチ化とコミット削減で桁違いに速くなる
3. **バッチ化は端数までテストする**：割り切れる件数だけのテストは、こぼれた行を見逃す

まだ改善の余地はあり、次はCSV読み込み側のストリーム化を検討しています。一件ずつの処理が前提だった実装に疑問を持つきっかけとして、この記録が役に立てば幸いです。