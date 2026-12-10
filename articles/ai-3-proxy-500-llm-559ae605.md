---
title: "AIエージェントを止めない3状態ヘルス設計：再起動・proxy 500・LLM枠枯渇を横断する"
emoji: "🩺"
type: "tech"
topics: ["claude-code", "health-check", "python", "operations"]
published: false
---

## はじめに

AIエージェントを日々の業務に組み込んで数ヶ月、私は3系統の「止まり方」を経験した。

1. **PC再起動後の全面停止** — 再起動のタイミングでプロセスとスケジューラ登録の両方が消え、誰も気づかないまま半日止まっていた
2. **プロキシの断続的な500** — 上流プロキシが5xxを