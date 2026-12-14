# zenn-metrics CDP方式収集 設計書（L1538）

- date: 2026-12-15
- status: approved（MLR r1 4機24指摘統合改訂版・ふくけい承認2026-12-15）
- 正典: 01_DECISIONS/zenn/2026-12-14_zenn-metricsログイン経路判定とWSLg投影断解決.md（前段）
- MLR記録: obsidian-ssot/60_MLR_LOGS/2026-12-15_zenn-metricsCDP方式設計/（fc2f834f）
- 先行spec: docs/superpowers/specs/2026-10-25-転載ドリップ効果測定ループ-design.md（note側）

## 1. 背景と問題

- Zenn側記事ビュー収集はdurable cron id=37（毎週日8:17）でCCが取得する「CC取得方式」。WSL側Zennプロファイルのログインは2026-12-14の実験で無効化され〔空プロファイル+Cookie注入済みDB・実測〕、12-20以降の実行が失敗確定。
- WSL側ChromeからのZennログインはTurnstile/Google/サーバに全面的に拒否〔2026-12-14実測・正典参照〕。Windows本物のChrome・専用プロファイル（`C:\Users\yn441\AppData\Local\zenn-metrics-profile`）でのログインのみ成功。
- Cookie移植は値ハッシュ完全一致でもサーバ拒否〔実測〕→「Cookieを持ち運ぶ」構造自体を廃止し、ブラウジングをWindows Chrome内で完結させるCDP方式へ変更する。
- エグレスIP差がサーバ拒否の真因という仮説は**未検証**〔【仮説・未検証】・CDP接続まで実測済み/CDP経由ブラウジングは未実施〕。

## 2. 当初目的

Zenn側収集を、Zennログイン必須でも壊れない恒久経路にし、ふくけいが触らないでも自動で回り続ける状態にする（要望W2）。

## 3. 決定事項（ふくけい回答済み・2026-12-15）

| 項目 | 決定 |
|---|---|
| 実行方式 | system cron化（pythonスクリプト・CC不要・durable発火漏れリスク解消） |
| ポート橋渡し | netsh portproxy 9444→9445（ふくけい管理者実行1回）+ファイアウォールはWSLサブネットのみ許可 |
| Chrome起動 | 都度起動・収集後に終了（常駐しない） |
| 頻度 | 毎日（CC取得方式の廃止で日次が無償化・note側と同型） |

## 4. Phase0単体実験（最優先昇格条件・MLR 3機一致critical）

**本specの実装・cron設置は、この実験が合格するまで着手しない。**

手順（手動・CC実行可）:
1. Windows Chromeを専用プロファイル+`--remote-debugging-port=9445`で起動（powershell.exe interop経由・前回実測あり）
2. WSL側portproxy（9444→9445）経由で `http://127.0.0.1:9444/json/version` に到達
3. playwright `connect_over_cdp` で `zenn.dev/dashboard/stats` に遷移
4. **合格条件**: ログイン済み状態でHTTP 200・記事統計HTML取得・title/views欠落0（抽出検証を同時実行）
5. 併せて実測: ①`netsh interface portproxy show all` のWindows再起動後永続性 ②同プロファイルChrome多重起動時の挙動（SingletonLock・起動競合）③CDP接続の安定性（メモリ・接続維持）

**失敗時**: 設計白紙に戻す。IP差仮説のfalsificationを更新〔「CDP接続でも拒否される」→IP差以外（TLS指紋/アプリ層ボット判定）が真因の可能性〕し、次手（WSL2 mirrored networking で IPv6対応後の再挑戦）を正典に記録する。

## 5. アーキテクチャ

```
WSL system cron（新設・毎日8:23）
 └ ~/bin/repost-zenn-cdp-collect.sh（flock+当日成功スタンプ・EXIT=3 skip・専用ログ）
    └ zenn repo scripts/repost_zenn_cdp_collect.py（本体）
       1. CDP到達チェック（http://127.0.0.1:9444/json/version）
          → 到達不可なら powershell.exe で Windows Chrome起動（専用プロファイル+9445）
          → 起動成功時にPID記録（~/.cache/repost-metrics/zenn-chrome.pid）
          → 起動失敗（プロファイルロック等）はDiscord通知・exit非ゼロ
       2. playwright connect_over_cdp → zenn.dev/dashboard/stats
          「もっと読み込む」全展開（上限20回）→ 記事別ビュー抽出
          → dashboard→ログインページ遷移を検知したら
             「Windows Chromeで手動ログイン要」をDiscord通知・exit非ゼロ
       3. 抽出検証: title/views欠落≥1件で中止・Discord 1行通知・exit非ゼロ
          （2026-11-22 title=null事故の恒久策をスクリプト側に移植）
       4. metrics.jsonl 追記（schema変更なし・platform:zenn・累計値+日付）
       5. Chrome終了: 記録PIDのみ Stop-Process → 消滅polling確認
          → 残存時 taskkill /PID フォールバック+Discord通知
```

## 6. コンポーネント

| コンポーネント | 責務 | 依存 |
|---|---|---|
| `~/bin/repost-zenn-cdp-collect.sh` | flock排他・当日成功スタンプ・ログ出力・本体呼出 | crontab |
| `scripts/repost_zenn_cdp_collect.py` | CDP接続・Chromeライフサイクル・抽出・検証・追記 | playwright・Windows Chrome・portproxy |
| portproxy+ファイアウォール規則 | WSL→Windows CDP橋渡し | ふくけい管理者実行1回・再適用バッチスクリプトをSSOTに保存 |
| 既存 `repost_collect_metrics.py` | note側のみ継続（`--note-only`）・zenn側は未使用化 | 変更なし |

## 7. セキュリティ

- Cookie値・トークン値は一切移植・表示しない（値非接触設計）
- Chrome CDPは127.0.0.1バインドのみ〔--remote-debugging-address構造〕→portproxy経由の到達はファイアウォールでWSLサブネット（172.16.0.0/12）に限定・個別IP固定を避けWSL IP変更に耐える
- 暴露ウィンドウ: portproxyは常時存在するが接続先（Chrome:9445）は収集時のみ起動のため、実効的な開放は「Chrome起動〜終了の毎日数十秒〜数分」
- ポート9444/9445は既存実績値（前回のログイン戦で使用済み・管理者許可は削除済みのため再設定が必要）

## 8. 検証計画（cron-setup規定路線）

| ケース | 方法 | 合格条件 |
|---|---|---|
| 正常系（dry-run） | スクリプト手動実行 | metrics.jsonlにplatform:zenn行追記・EXIT=0 |
| 正常系（本番cron） | 当日のcron発火 | 同上・EXIT=0 |
| 異常系（排他） | 同日2回実行 | 2回目EXIT=3 skip |
| 異常系（Chrome残置） | 終了処理強制中断後に再実行 | PID殺し+Discord通知・次回起動成功 |
| 境界（PCオフ） | Windowsオフ状態での発火 | 通知なし静かに欠損（欠損日は翌日再試行・fail条件は3日連続欠損） |
| 復旧フロー | ログイン切れ模擬 | 通知→手動ログイン→翌日自動回収 |

fail条件（事前固定）: 実装後も**3日連続でexit非ゼロ**が続いた時、または**ログイン切れ通知が月3回以上**発生した時（恒久性の定義違反）。

## 9. id=37退役条件（数値）

1. Phase0実験合格 → 2. 実装+cron設置 → 3. **id=37のdurable cronを停止**（削除は保留・二重書込回避のため新経路の観察開始時に旧経路を先に止める）→ 4. 観察: **7日連続exit=0かつ抽出件数≥metrics.jsonl既存のzenn slug数** → 5. id=37削除+`自動化.md`更新

昇格前に失敗が2回連続したらid=37停止の見直しをふくけい判断に仰ぐ。

## 10. 恒久性の定義

「手動介入（Windows Chromeでの再ログイン）が**月1回以下**で収集が回り続ける状態」。remember_user_tokenの切れ頻度は観察期間で実測する。自動トークン注入は却下〔Cookie値一致でもサーバ拒否の実測・2026-12-14〕。

## 11. 副作用・影響

- cron id=37は上記の退役条件で削除（`自動化.md` Cron表更新込み）
- `repost_collect_metrics.py` のzenn側は未使用化（ファイル残置・`--note-only`運用継続）
- note側収集（cron id=36）には影響しない（別スクリプト・別プロファイル）
- Zennアクセス時刻はnote側7:53と30分以上ずらす（8:23・bot検出のアクセスパターン分散）

## 12. 実装フェーズ（writing-plansで詳細化）

1. Phase0単体実験（§4）
2. python本体実装（§5）
3. ラッパ+cron設置（§6）
4. 検証計画実施（§8）
5. Phase0観察期間→id=37退役（§9）
