---
title: "Rattle形式検証を5章から17章へ:goalとproof obligationの読み方"
emoji: 🔍
type: tech
topics: [Rattle, 形式検証, Python, Firebase]
published: false
---

## はじめに

私は公務員からIT系への転職を目指して学び直しを始め、その一環で形式検証ツール **Rattle**（Plutusコントラクト向けの自動検証ツール）の入門ガイドを自分のリポジトリにまとめてきました。最初は自前で書いた5章の小さなガイドでしたが、先日、公式Rattleガイドの日本語版（非公式翻訳・補足つき）を第10〜17章として追加し、全体で17章の構成になりました。

この作業で一番学びが大きかったのは、変換した翻訳章を原文と見比べたとき、**初期に自分が書いた「proof obligation」と「goals」の説明が原典とズレていた**ことに気づいたことです。本記事ではその修正の経緯を題材に、形式検証における「保証すべき条件」と「証明しない条件」の区別を、Pythonの小さな例で説明します。

## 1. 「保証する条件」と「証明しない条件」をPythonで見る

形式検証の入門でつまずきやすいのは、証明の対象と仮定の区別です。まずはごく小さな関数で考えてみます。

```python
def clamp(value: int, low: int, high: int) -> int:
    """前提: low <= high（呼び出し側が保証する）
       保証: low <= 戻り値 <= high
    """
    if value < low:
        return low
    if value > high:
        return high
    return value
```

この関数には2種類の条件があります。

- **保証する条件（証明するもの）**： どのような入力でも、戻り値が `low` 以上 `high` 以下になること
- **証明しない条件（仮定するもの）**： `low <= high` という前提。これは関数の中では確認せず、呼び出し側が守るべき約束

ここを混同すると破綻します。例えば `clamp(5, 10, 1)` は `10` を返し、保証条件を破ったように見えますが、これは `low(10) <= high(1)` という前提を破る呼び出しであり、**clamp自身の反例ではありません**。呼び出し側のバグです。

では検証ツールはどう反例を探すのか。簡単に模倣するとこうなります。

```python
def find_counterexample() -> tuple[int, int, int] | None:
    """前提 low <= high を満たす入力だけで、保証が破れるか総当たりで調べる"""
    for low in range(-5, 6):
        for high in range(-5, 6):
            if low > high:      # 前提を破る入力は検証対象外
                continue
            for value in range(-10, 11):
                result = clamp(value, low, high)
                if not (low <= result <= high):
                    return (value, low, high)  # 反例を発見
    return None  # 反例なし → この範囲では保証が成立
```

ポイントは「**前提を満たす入力だけを試す**」ことです。この総当たりでは範囲が限られますが、実ツールはもっと賢く探索します。Rattleが採用するCEGAR（反例に基づく