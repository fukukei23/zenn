---
title: "Claude Codeを「並走契約」で安定化する：画面統合からタブ事故までの実録"
emoji: 🤝
type: tech
topics:
  - claude-code
  - integration
  - testing
published: true
---

## はじめに

Claude Codeと並走して開発していると、次のような「曖昧な事故」に遭遇します。

- 画面統合したら同じ値が2箇所に表示され、片方だけ更新される
- IM連携が「たまに失敗する」が、理由が誰にもわからない
- タブの名前が勝手に変わるが、再現手順が不明

これらの共通点は、**「誰が状態を持ち、どこで異常に気づき、どう復旧するか」がどこにも書かれていない**ことです。私はこの3点を明文化したものを「並走契約」と呼び、自分のリポジトリ（cc-stories-guide）に話数付きの実録として積み重ねています。本記事では直近の3話を横断しながら、契約をPythonのProtocolで型に落とし、pytestで再現可能なテストへ変える方法を紹介します。

## 1. 3つの実録に見る「再現しない事故」の正体

**076話：M5 Screen統合と並走契約7件。** 複数の作業ペインを1画面に統合したとき、統合に関わる状態（選択中の項目、表示モード、未保存フラグなど）が7つあり、うち2つが「統合前後の両方で保持」されて同期ズレを起こしました。対応として、7つの状態すべてに所有者を1つずつ割り当てる「並走契約7件」を作りました。

**077話：AutoClaw IM連携の3段階切り分け。** IM通知が届かない障害を、①プロセスが届いているか、②セッションが通っているか、③ペイロードを解釈できているか、の3段階に分解し、各段階に観測点（ログとヘルスチェック）を置きました。結果は「解釈失敗」に絞り込めました。切り分け前は「たまに失敗する」、切り分け後は「形式が変わると落ちる」。この差は大きいです。

**078話：タブ名変更の7経路実測。** 「タブの名前が勝手に変わる」という報告に対し、起こり得る経路を7つに洗い出して1つずつ実測したところ、実際に壊れていたのは1経路だけでした。再現しない事故ではなく、**単に「経路のリスト」がなかっただけ**です。

3話を貫く教訓はシンプルです。事故を防ぎたければ契約を書く。壊れたときのために観測点を置く。

## 2. 契約の3要素をPythonのProtocolで型にする

契約は文書だけでは腐ります。そこでPythonのProtocolを使い、機械が検査できる形にします。Protocolは「このメソッド群を持っていれば合格」という構造の約束で、継承なしに守れているか検査できます。初心者向けに言えば、クラスの「形」だけを規定する型です。

```python
from typing import Protocol, runtime_checkable

@runtime_checkable
class SidecarContract(Protocol):
    """並走契約：3要素を1つの型にする"""

    @property
    def owner(self) -> str:
        """状態の所有者。必ず一意な名前を持つ"""
        ...

    def observe(self) -> dict[str, object]:
        """異常の観測点。常に測定値を返す（異常時に黙らない）"""
        ...

    def recover(self) -> bool:
        """復旧手段。何度呼んでも同じ結果になる（冪等）"""
        ...
```

契約を満たすかの検査自体も関数にすると、テストとレビューの両方で使えます。

```python
def assert_contract(component: SidecarContract) -> None:
    # owner が一意であること（076話の教訓：1状態1所有者）
    assert component.owner and component.owner != "?"
    # observe は必ず測定値を返すこと（077話の教訓：異常時に沈黙しない）
    assert component.observe() is not None
    # recover は冪等であること（復旧を2回実行しても壊れない）
    first = component.recover()
    assert component.recover() == first
```

076話の同期ズレは `owner` の一意性検査で、077話の沈黙する連携は `observe` の必答検査で、それぞれ機械的に守れるようになります。

## 3. 「7経路」をpytestのパラメータ化テストに落とす

078話の核心は、曖昧な報告を経路のリストに分解した点です。分解したリストは、pytestの `parametrize`（同じテストをデータの数だけ自動生成する機能）にそのまま移せます。`TabHarness` は各経路のシナリオを再生する小さな試験装置です。

```python
import pytest

TAB_RENAME_ROUTES = [
    "extension_command",   # 拡張機能コマンド経由
    "terminal_title_seq",  # タイトル変更エスケープシーケンス経由
    "session_restore",     # 復元時に前回名を適用する経路
    "shared_config_write", # 設定ファイルを2ツールが書く経由
    "focus_hook",          # フォーカスイベントで書き換える経由
    "spawn_env_override",  # 子プロセス起動時の環境変数経由
    "preset_apply",        # プリセット適用の誤操作経由
]

@pytest.mark.parametrize("route", TAB_RENAME_ROUTES)
def test_tab_name_is_stable(route: str) -> None:
    harness = TabHarness(route=route, workdir="/path/to/sandbox")
    before = harness.tab_name()
    harness.run_scenario()
    assert harness.tab_name() == before, f"経路 {route} でタブ名が変化"
```

これで7本のテストが自動生成され、実測では `shared_config_write` だけが赤くなりました。原因は「設定ファイルを2つのツールが同時に書く」経路で、書き込みを1つの所有者に集約（契約の `owner` に指定）して解決しています。重要なのは順序です。**原因を探してからテストを書くのではなく、経路を列挙して全部回し、赤い1本を潰す。** これで「直したつもり」がなくなります。

## おわりに

並走契約の3要素（状態の所有者・異常の観測点・復旧手段）は、AI連携に限定されない汎用の枠組みです。国家公務員の業務改善で属人化した運用を整理するときも、同じ問いが使えます——この帳票は誰のものか、不整合はどの段階で発見するか、訂正は誰がどう行うか。

曖昧な事故を経路のリストに変え、リストをテストに変える。この変換を1つ持っていれば、AIとの並走は怖くありません。みなさんも「再現しない事故」を7経路のリストに分解するところから、始めてみてください。