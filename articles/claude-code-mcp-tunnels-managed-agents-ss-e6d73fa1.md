---
title: "Claude Code新機能を比較して選ぶ：MCP tunnels・managed agents・SSH"
emoji: "🔌"
type: "tech"
topics: ["claude-code", "mcp", "ssh", "operations"]
published: true
---

## はじめに

Claude Codeの公式ドキュメント、ここ1ヶ月ほどの更新ペースがすさまじい。私が管理しているドキュメント索引リポジトリでは、直近7回の取り込みで **MCP tunnels・self-hosted managed agents・desktop SSH・sandbox API** まわりのページが合計50ページ以上追加され、索引は581ページまで膨れ上がった。

機能が増えるのはありがたいのですが、初心者にとっては「結局、自分はどれを使えばいいの？」という混乱も生みやすい。実際、周囲でも「リモートのMCPサーバーに繋ぎたいだけなのに、SSHのドキュメントを読んで余計に迷った」という声を耳にした。

そこで本記事では、4つの新機能を **ローカル開発・遠隔運用・自己ホスト** の3シーンに振り分け、最小構成のJSONと確認コマンドつきで選び方を解説します。

## 4つの新機能を一言で整理

まずは全体像です。

| 機能 | 一言でいうと | 向いている場面 |
|---|---|---|
| MCP tunnels | リモートのMCPサーバーへ安全に接続する | ローカル開発 |
| desktop SSH | デスクトップUIのまま遠隔マシンで作業する | 遠隔運用 |
| self-hosted managed agents | 自前のサーバーで非同期にエージェントを動かす | 自己ホスト |
| sandbox API | 権限を絞った環境でコードを実行する | 自己ホスト・CI |

紛らわしいのは「どれもリモートの何かを扱う」ように見える点です。判断軸はシンプルに2つだけです。

1. **繋ぎたい先が「ツール（MCPサーバー）」か「マシン・実行環境」か**
2. **作業が「同期（対話しながら）」か「非同期（投げて放置）」か**

この2軸で分類すると、MCP tunnelsは「ツール×同期」、desktop SSHは「マシン×同期」、self-hosted managed agentsは「実行環境×非同期」となります。sandbox APIは、生成したコードを権限を絞った環境で実行するための補助機能です。

## 3シーン別の選び方と最小構成

### シーン1: ローカル開発 → MCP tunnels

ローカルで開発しつつ、社内共有のMCPサーバー（ドキュメント検索やログ照会など）を使いたいケース。プロジェクト直下の `.mcp.json` に数行を書くだけで、トンネル経由の接続が始められます。

```json
{
  "mcpServers": {
    "docs-search": {
      "type": "http",
      "url": "https://mcp.example.internal/tunnel"
    }
  }
}
```

接続確認はCLIで十分です。

```bash
claude mcp list
claude mcp get docs-search
```

1つの注意点：登録直後は `claude` を一度起動し直さないと一覧に反映されないことがあります。私は最初「設定したのに繋がらない」と焦りましたが、再起動であっさり解決しました。

### シーン2: 遠隔運用 → desktop SSH

「手元のUIの操作感のまま、本番に近い環境で作業したい」ケース。SSH接続先をデスクトップアプリに登録すると、ローカルと同じ操作感で遠隔マシン上のClaude Codeが動きます。tmux＋CLIでの運用から移行しようとしているチームには、特に移行しやすい体験です。

ここで私が実際に踏んだ穴は **バージョンずれ** です。手元と遠隔でClaude Codeのバージョンが異なると、同じプロンプトでも挙動が変わることがあります。接続後まず `claude --version` を打って両者の一致を確認するのが癖になるのでおすすめです。

### シーン3: 自己ホスト → managed agents + sandbox API

夜間バッチのように「タスクを投げて結果だけ受け取る」運用のケース。self-hosted managed agentsは自前サーバーでの非同期実行を、sandbox APIは権限を絞った環境でのコード実行を受け持ちます。組み合わせると、エージェントが生成したコードを、異常が起きても影響が封じ込められたサンドボックス環境で実行し、結果を検証するパイプラインを組めます。

以下は、ヘッドレスモード（`-p`）でタスクを実行し、JSONで結果を受け取るPythonの疎通確認スクリプトです。

```python
import json
import subprocess

def run_review_task(repo_path: str) -> str:
    """夜間バッチ用: 指定リポジトリの差分要約を取得する"""
    proc = subprocess.run(
        ["claude", "-p", "直近1コミットの差分を要約して",
         "--output-format", "json"],
        cwd=repo_path,          # 対象リポジトリで実行
        capture_output=True,
        text=True,
        timeout=600,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip())
    return json.loads(proc.stdout)["result"]

if __name__ == "__main__":
    print(run_review_task("/path/to/repo"))
```

## 導入前に押さえておきたい3つのポイント

最後に、実運用で学んだ注意点を3つ挙げます。

1. **前提を先に確認する** — `claude --version` と `claude mcp list` を最初に打つ。特に複数マシンをまたぐ運用では、ここでずれを検出できるかが分かれ目です。
2. **最小構成から始める** — オプションを全部盛りしたJSONで設定すると、トラブル時に原因を切り分けにくくなります。まず1サーバー・1オプションで繋がることを確認してから足します。
3. **自己ホスト前に法的チェックを入れる** — エージェントが生成物を扱う運用では、入力素材への使用許諾、生成物と既存意匠との類似性、AIプロバイダーの利用規約への適合を事前に確認しておくと安心です。私のリポジトリでもこの部分のチェック項目を何度も拡張しており、後付けは割に合わないと実感しています。

## おわりに

4つの新機能の選び方は、要するにこの3行に集約されます。

- リモートのツールに繋ぎたい → **MCP tunnels**
- リモートマシンで対話作業したい → **desktop SSH**
- タスクを投げて結果だけ欲しい → **self-hosted managed agents ＋ sandbox API**

迷ったら、自分の作業を「同期か非同期か」「ツールかマシンか」で分類してみてください。答えは自然に決まるはずです。まずは最小構成のJSONを1つ書いて、`claude mcp list` で疎通を確認するところから始めてみてはいかがでしょうか。