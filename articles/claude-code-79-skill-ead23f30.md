---
title: 【Claude Code】79個のSkillをローカル分離する：既定無効化で事故を防ぐ設定術
emoji: 🧰
type: tech
topics: ["claude-code", "skill", "設定", "運用"]
published: false
---

## はじめに

Claude Codeを使い込むと、Agent Skillsがいつのまにか増えていきます。公式サンプル、自作、ブログで見つけた便利そうなもの……と集めていたら、私の手元では79個になっていました。

最初はすべてを個人用のskillsディレクトリに置いていましたが、しばらく運用して「これでは事故が起きる」と確信し、**全Skillを「skills-archive」というアーカイブ用ディレクトリに退避し、ローカルmarketplace経由で必要なものだけ有効化する**運用に切り替えました。この記事では、その構成を初心者でも再現できる形で解説します。

## 1. 全Skillを常時読み込ませない3つの理由

79個のSkillをすべて常時有効にしていた頃、次の問題に当たりました。

**理由1: 関係ないタスクでSkillが呼ばれる（誤発火）**
Skillはdescriptionを手がかりに自動選択されます。79個もあると似た説明のSkillが増え、「ちょっとした変換を頼んだだけなのに別の大掛かりなSkillが動いた」ということが起きやすくなります。

**理由2: 名前空間の衝突**
複数の入手経路から同名・類似名のSkillが混在し、どれが呼ばれているのか分からなくなります。`convert`ひとつ取っても用途がバラバラでした。

**理由3: 差分管理が困難**
79個を手動同期するのは現実的ではありません。Gitで管理したいが、ガイド用リポジトリに生のSkillを直置きするのは構成が汚くなります。

これらの解として「**アーカイブに隔離し、既定は無効。使うものだけplugin単位で有効化**」という方針を採用しました。plugin名が名前空間になるため、衝突問題も同時に解消します。

## 2. skills-archiveをローカルmarketplaceとして分離する

まず全Skillを1つのディレクトリツリーに集め、plugin単位（1〜数個のSkillのまとまり）に整理します。

```
/path/to/skills-archive/
├── .claude-plugin/
│   └── marketplace.json      # ローカルmarketplaceの定義
└── plugins/
    ├── docx/
    │   ├── .claude-plugin/plugin.json
    │   └── skills/docx/SKILL.md
    ├── slides/
    │   ├── .claude-plugin/plugin.json
    │   └── skills/slides/SKILL.md
    └── ...（79個分を整理）
```

marketplaceの定義はごくシンプルです。

```json
{
  "name": "skills-archive",
  "owner": { "name": "guide-maintainer" },
  "plugins": [
    {
      "name": "docx",
      "source": "./plugins/docx",
      "description": "Word文書の作成・編集"
    },
    {
      "name": "slides",
      "source": "./plugins/slides",
      "description": "スライド資料の生成"
    }
  ]
}
```

このディレクトリをClaude Codeにローカルmarketplaceとして登録します。

```bash
# marketplaceに登録（Claude Codeのセッション内で実行）
/plugin marketplace add /path/to/skills-archive

# 必要なpluginだけインストール
/plugin install docx@skills-archive
```

**既定を無効化する**ポイントがsettings.jsonです。ここが今回の核です。

```json
{
  "enabledPlugins": {
    "docx@skills-archive": false,
    "slides@skills-archive": false
  }
}
```

`plugin名@marketplace名`をキーに`false`を指定しておくと、意図せず有効化される事故を防げます。本当に使うときだけ、該当エントリを`true`に変更するか、セッション内で`/plugin`コマンドから有効化します。名前空間も`docx@skills-archive`と一意に定まるため、衝突の心配がありません。

## 3. 79個の棚卸しと名前衝突チェックをPythonで自動化する

分離作業で最初に必要になるのが「何がどこにあるか」の一覧です。手作業は確実に漏れるので、SKILL.mdのfrontmatterを走査するPythonスクリプトを書きました。

```python
from pathlib import Path
import re
import csv
from collections import Counter

def parse_frontmatter(text: str) -> dict:
    """SKILL.md先頭のYAML frontmatterを簡易パースする"""
    match = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
    if not match:
        return {}
    meta = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip().strip("'\"")
    return meta

def main():
    root = Path("/path/to/skills-archive")
    rows = []
    for skill_md in root.rglob("SKILL.md"):
        meta = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
        rows.append({
            "plugin": skill_md.relative_to(root).parts[1],
            "skill": meta.get("name", skill_md.parent.name),
            "description": meta.get("description", "(descriptionなし)"),
        })

    # 名前の重複を検出（衝突の元）
    names = [r["skill"] for r in rows]
    dupes = [n for n, c in Counter(names).items() if c > 1]
    print(f"total: {len(rows)} skills")
    if dupes:
        print(f"⚠ 重複スキル名: {dupes}")

    with open("skills_inventory.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["plugin", "skill", "description"])
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda r: r["plugin"]))

if __name__ == "__main__":
    main()
```

このスクリプトを実行すると、79個のSkillが「plugin / skill名 / 説明」のCSVに出力されます。私の場合、descriptionが空のSkillが数個、名前の重複候補が2組見つかり、分離前に修正できました。**棚卸しから始めると、marketplace.jsonに書くplugin分割の設計も自然に決まります**。

## 4. 誤設定から戻す手順

運用中に「全plugin有効になってしまった」「必要なSkillが呼ばれない」というトラブルは起こります。戻し方は次の3段階です。

1. **状態確認**: セッション内で`/plugin`を開き、有効なplugin一覧が意図どおりか確認する
2. **設定を戻す**: settings.jsonの`enabledPlugins`で、余計なエントリを`false`に戻す（または削除する）。settings.jsonはGit管理しておくと、`git diff`で誰がいつ変更したか追えて安心です
3. **marketplaceごと外す**: 構成自体を疑うときは`/plugin marketplace remove skills-archive`で登録解除し、marketplace.jsonの記載を確認してから再登録する

重要なのは「設定をバージョン管理しておけば、いつでも1コマンドで前の状態に戻せる」ことです。個人運用でもこの習慣は事故対応力が段違いになります。

## おわりに

この運用の**採用理由**は「誤発火の防止」「名前空間の分離」「選択的 有効化による安定動作」の3点で、**撤回条件**は「Skillの選択精度が改善し常時読み込みでも事故が起きなくなった場合」と「plugin数の管理コストがメリットを上回った場合」として文書に記録してあります。判断基準を残しておくと、半年後に自分の判断を見直せます。

「79個のSkillをローカルmarketplaceで分離し、settings.jsonによる既定無効化で事故を防ぐ運用を設計・導入した」——これはそのまま、Claude Code導入におけるエージェント運用設計の実務経験として語れる形です。まずは10個ほどのSkillで小さく始めて、増えてきたらこの構成へ移行するのがおすすめです。