---
title: "Claude Codeに9項目の法務ゲートを追加した話：公開前チェックをJSON Schema化"
emoji: "⚖️"
type: "tech"
topics: ["claude-code", "python", "json-schema", "legal-tech", "IT転職"]
published: false
---

## はじめに

Claude Codeを使って社内向けのドキュメントやツールを整備していると、ふと手が止まることがあります。「これ、公開して本当に大丈夫か？」という場面です。

自分は法務の専門家ではありません。しかしドキュメントをGitHub Pagesで公開する以上、著作権・商標・ライセンスあたりは最低限見ないといけない。最初は4項目のチェックリストで始めたのですが、運用するうちに「これも見ないとまずかった」と気づくことが増え、最終的に9項目まで拡張しました。その過程で「チェックリストをJSON Schema化し、Pythonの検証器で機械的に判定する」仕組みを作ったので、その判断過程をまとめます。

## 1. 4→5→9項目、ゲートを広げた判断過程

最初の4項目は、エンジニアなら誰でも思い浮かぶものです。

1. **文章・コードの著作権**（他サイト・他社コードの無断転載がないか）
2. **商標**（他社ロゴや商品名の使われ方）
3. **OSSライセンス**（表記義務のあるライセンスを正しく表示しているか）
4. **機密情報・個人情報**（社内情報が漏れていないか）

転機は「意匠権」を知ったときでした。UIの見た目そのものが意匠権の保護対象になりうる、という点です。著作権は「コードや文章のコピー」を見るのに対し、意匠は「画面レイアウトや図形が似ているか」という軸で判断されます。つまり**一字一句コピーしていなくてもアウトになりうる**。これが5項目目の追加です。同時に、クリーンルーム実装（元資料を見ずに書き直す作法）が「何を防げて何を防げないか」を明記しました。クリーンルームは著作権のコピーには効きますが、意匠の類似や形態模倣までは防ぎきれません。

さらに運用を続けると、別の論点が浮かんできました。

5. **特許**（「実装方法そのもの」が権利化されているケース）
6. **素材の著作権**（画像・アイコン・フォントは文章とは管理が別）
7. **形態模倣**（不競法まわり。「パッと見でそっくり」な問題）
8. **AIプロバイダー規約**（生成物の公開可否などの利用条件）

拡張の判断基準は一貫しています。**「公開後に取り消すコストが高いもの」を優先的に必須ゲートにする**。削除すれば済む軽微な問題は警告に回し、取り消しが効きにくい（拡散済み・信用失墜につながる）ものは公開前に止める。この方針があると、項目を増やすときに迷いません。

## 2. 必須／警告／保留の3段階をJSON Schemaに落とす

9項目に増えたとき、素朴なチェックリストでは破綻しました。「すべて確認しました」にチェックを付けるだけで、**誰が・何を根拠に判断したのかが残らない**からです。そこで各ゲートに3段階のseverity（重大度）を持たせ、判断根拠を構造化データとして記録することにしました。

- **required**：evidence（判断根拠）が空なら公開不可
- **warning**：公開は可能だが、判断記録を残す
- **deferred**：自分では判断できず、専門家確認に保留

JSON Schemaとは「JSON文書の形を定義する仕様書」です。`enum`で値を限定すれば、タイポによる「requierd」のような入力ミスも防げます。

```json
{
  "type": "object",
  "required": ["doc", "gates"],
  "properties": {
    "doc": { "type": "string" },
    "gates": {
      "type": "array",
      "minItems": 9,
      "items": {
        "type": "object",
        "required": ["id", "severity", "question", "evidence"],
        "properties": {
          "id": {
            "enum": [
              "copyright_text", "copyright_asset", "trademark",
              "design_ui", "patent", "trade_dress",
              "license_oss", "ai_provider_tos", "confidential"
            ]
          },
          "severity": { "enum": ["required", "warning", "deferred"] },
          "question": { "type": "string", "minLength": 10 },
          "evidence": { "type": "string" },
          "deferred_to": { "type": "string" }
        }
      }
    }
  }
}
```

`minItems: 9`で「9項目あるはずなのに7項目しか埋めていない」という漏れも構造レベルで検出できます。

## 3. Python検証器で判断根拠をレビュー可能にする

スキーマ検証はあくまで「形」のチェックです。実運用で効いたのは、severityごとのビジネスルールをPythonで足したことでした。

```python
"""legal_gate.py --- 公開前法務ゲート検証器"""
import json
import sys
from jsonschema import Draft202012Validator

SCHEMA_PATH = "/path/to/legal_gate.schema.json"

def validate_report(report_path: str) -> int:
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        schema = json.load(f)
    with open(report_path, encoding="utf-8") as f:
        report = json.load(f)

    # 1) 構造チェック（9項目・enum・必須キー）
    errors = list(Draft202012Validator(schema).iter_errors(report))
    for e in errors:
        print(f"[SCHEMA] {list(e.path)}: {e.message}")
    if errors:
        return 1

    # 2) ルール: severityごとに必須の情報を変える
    failed = False
    for gate in report["gates"]:
        if gate["severity"] == "required" and not gate["evidence"].strip():
            print(f"[必須NG] {gate['id']}: 判断根拠が空です")
            failed = True
        if gate["severity"] == "deferred" and not gate.get("deferred_to"):
            print(f"[保留NG] {gate['id']}: 確認先が未記入です")
            failed = True

    if failed:
        return 1
    print("9項目すべてのゲートを通過しました")
    return 0

if __name__ == "__main__":
    sys.exit(validate_report(sys.argv[1]))
```

ポイントは、**required項目には根拠の記述を強制する**ことです。Claude Codeに各ゲートの質問へ回答・evidence起草させた上で、人間は「evidenceが空白でないか」「根拠として成立しているか」だけを見ればよくなる。法務の専門知識がなくても、判断プロセスのレビューには参加できる状態です。この検証器はClaude Codeのフックやスキルから呼び出すことで、公開フローの途中に自動で挟めます。

## おわりに

9項目の法務ゲートは、一朝一夕で設計したものではありません。4項目→5項目→9項目と、実際に不安になった論点を拾い上げて育てたものです。意匠・特許・形態模倣・AI規約のように、エンジニアが普段意識しない軸こそ、公開後に痛い目を見やすいと実感しました。

構造化の効果は大きく2つです。**判断漏れをスキーマが防ぎ、判断根拠をデータが残す**。法務知識が乏しい実装者でも、レビュー可能な形に変換される点が一番の価値だと思っています。

異職種からエンジニアに転身した方ほど「自分がわからない領域」を扱う機会は多いはずです。そのとき「わからない」を保留ラベルとして構造化し、専門家の確認を待てる設計にする──これは法務に限らず効くスキルだと思います。ゲートは完成形ではなく、事故のたびに項目を足していくものとして運用を続けていきます。