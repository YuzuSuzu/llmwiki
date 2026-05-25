"""自然文クエリのトークン分割 (T24-BS)。

「賢者がタイトルの本」のような自然文を `[賢者, タイトル, 本]` に分割し、
SearchService の OR 検索で使えるようにする。形態素解析は使わず、
**ストップワード (助詞) リスト + 空白** での簡易分割で実装する。

設計判断:
    - 形態素解析 (mecab/sudachi) は依存追加が大きいため採用しない
    - 日本語助詞 + 記号で素朴に split することで、ある程度の自然文に対応
    - トークン長 < 2 文字は除外 (1 文字は noise が多い)
    - body_fts (trigram) は 3 文字以上推奨だが、SearchService 側で fts_min_len を
      別途指定する (本モジュールは generic な抽出のみ)

参照:
    - ``doc/runbooks/db_operations.md`` UC8 (FTS5 trigram の特性)
    - ``src/feature_locator/application/search/search_service.py``
"""

from __future__ import annotations

import re

#: 日本語助詞 / よく使う接続表現 (1-2 文字、stop word として除外)。
#: 「タイトルの」「賢者が」のような長文クエリで意味のある名詞だけを残すため。
_JA_STOP_TOKENS: frozenset[str] = frozenset(
    {
        # 格助詞
        "が", "の", "を", "に", "へ", "と", "で", "より", "から", "まで",
        # 副助詞・係助詞
        "は", "も", "こそ", "さえ", "でも", "しか", "だけ", "ばかり", "ほど", "など",
        "なり", "やら", "か", "や",
        # 接続助詞・終助詞
        "て", "ても", "ば", "けど", "けれど", "けれども", "のに", "ので", "から", "し",
        "ね", "よ", "な", "ぞ", "わ", "さ",
        # コピュラ・補助
        "だ", "です", "ます", "である", "だった", "でした", "ます", "した",
        # 指示語 (検索 noise になりやすい)
        "これ", "それ", "あれ", "どれ", "この", "その", "あの", "どの",
        "ここ", "そこ", "あそこ", "どこ",
        # 疑問詞 (一般的、特定情報なし)
        "なに", "なん", "誰", "いつ", "なぜ", "どう",
        # 一般語 (検索 noise)
        "もの", "こと", "ため", "よう", "とき", "ところ",
    }
)

#: 区切り文字 (空白 + 記号類)。日本語の句点 / 読点 / カギ括弧 / 半角記号など。
#: クエリを最初にここで split する。
_DELIMITERS: re.Pattern[str] = re.compile(
    r"[\s　、。,.!?！?「」『』【】\(\)\[\]<>《》〈〉…・/／\\|｜:：;；\-_+=*&^%$#@~`'\"]+"
)

#: 助詞境界での再分割 (上記 split 後の各セグメントに対し適用)。
#: 「賢者が」「タイトルの」のように助詞末尾を持つトークンを「賢者|タイトル|」に再分割。
_PARTICLE_SUFFIX: re.Pattern[str] = re.compile(
    r"(が|の|は|を|に|へ|で|と|から|まで|より|や|も|か)$"
)

#: ひらがな助詞を delimiter として中間 split する (T24-BS 追加)。
#: 「賢者がタイトルの本」を「賢者」「タイトル」「本」に分割するため。
#: 注意: カタカナ語の途中にひらがなが混ざるケース (例:「サンタの帽子」を
#: 「サン」「タ」「帽子」と誤分割する) のリスクはあるが、検索用途では
#: false positive のほうが false negative より許容される (OR 検索なので)。
_PARTICLE_DELIMITER: re.Pattern[str] = re.compile(
    r"(?:から|まで|より|けど|ので|のに|でも|でわ|だが|ます|です)"
    r"|(?:が|の|は|を|に|へ|で|と|や|も|か)"
)


def tokenize(query: str, *, min_len: int = 2, max_tokens: int = 8) -> list[str]:
    """自然文クエリを検索用トークン列に分割する。

    Args:
        query: 入力クエリ (例: 「賢者がタイトルの本」)
        min_len: トークン最小長 (既定 2 文字、1 文字は noise として除外)
        max_tokens: 抽出する最大トークン数 (既定 8、OR 検索の爆発防止)

    Returns:
        重複除去済の名詞候補リスト (順序は出現順を保つ)。
        例: 「賢者がタイトルの本」→ ``["賢者", "タイトル"]`` (「本」は 1 文字なので除外、
        min_len=1 なら ``["賢者", "タイトル", "本"]``)。

    Notes:
        - 形態素解析を使わないため精度は限定的だが、依存ゼロで動作
        - 短いクエリ (例: 「賢者」単独) は元のまま 1 トークン返す
        - 全てがストップワードの場合は空リスト
    """
    if not query or not query.strip():
        return []

    # 1. 区切り文字で split (空白・記号で分割)
    raw_segments = [s for s in _DELIMITERS.split(query.strip()) if s]

    # 1.5. 各セグメントを助詞 delimiter でさらに split
    # 「賢者がタイトルの本」→「賢者」「タイトル」「本」
    sub_segments: list[str] = []
    for seg in raw_segments:
        parts = [s for s in _PARTICLE_DELIMITER.split(seg) if s]
        sub_segments.extend(parts)

    # 2. 各セグメントから助詞末尾を切り落とす + 助詞単体は除外
    tokens: list[str] = []
    seen: set[str] = set()
    for seg in sub_segments:
        # 助詞末尾を反復除去 (「賢者がの」→「賢者」)
        cleaned = seg
        prev = None
        while cleaned != prev:
            prev = cleaned
            cleaned = _PARTICLE_SUFFIX.sub("", cleaned)

        if not cleaned:
            continue
        if cleaned in _JA_STOP_TOKENS:
            continue
        if len(cleaned) < min_len:
            continue
        if cleaned in seen:
            continue

        tokens.append(cleaned)
        seen.add(cleaned)
        if len(tokens) >= max_tokens:
            break

    return tokens


def build_fts5_or_query(tokens: list[str]) -> str:
    """トークン列を FTS5 ``A OR B OR C`` クエリ文字列に変換する。

    各トークンはダブルクオートで囲み、内部のダブルクオートはエスケープする。
    空リストの場合は空文字を返す (呼出側で skip 判定)。

    Args:
        tokens: ``tokenize()`` の結果

    Returns:
        例: ``["賢者", "タイトル"]`` → ``'"賢者" OR "タイトル"'``
    """
    if not tokens:
        return ""
    quoted = []
    for t in tokens:
        # 内部 " を "" にエスケープ (FTS5 仕様)
        safe = t.replace('"', '""')
        quoted.append(f'"{safe}"')
    return " OR ".join(quoted)


__all__ = ["tokenize", "build_fts5_or_query"]
