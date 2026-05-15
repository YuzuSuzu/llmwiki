"""LlmGuardrail の Pre/Post 検証テスト (T14 Phase 8 / AC-05b)。"""

from __future__ import annotations

from feature_locator.domain.models.llm import (
    LlmRequest,
    LlmResponse,
)
from feature_locator.domain.services.llm_guardrail import LlmGuardrail

SID = "S-1-5-21-FAKE-USER"


def _build_request(
    *,
    visible_features: set[int],
    visible_files: set[int],
    structured: list[dict[str, object]],
    question: str = "在庫管理機能の仕様",
) -> LlmRequest:
    """テスト用の ``LlmRequest`` を組み立てる。"""
    return LlmRequest(
        question=question,
        requesting_sid=SID,
        visible_feature_ids=frozenset(visible_features),
        visible_file_ids=frozenset(visible_files),
        structured_results=tuple(structured),
    )


# --------------------------- Pre verify ---------------------------


def test_pre_verify_passes_when_all_ids_visible() -> None:
    """全 feature_id / file_id が可視なら ok=True。"""
    request = _build_request(
        visible_features={1, 2},
        visible_files={10, 20},
        structured=[
            {"feature_id": 1, "file_id": 10, "canonical_name": "在庫管理機能"},
            {"feature_id": 2, "file_id": 20, "canonical_name": "請求機能"},
        ],
    )
    result = LlmGuardrail().verify_pre(request)
    assert result.ok is True
    assert result.violated_keys == ()


def test_pre_verify_fails_when_feature_invisible() -> None:
    """structured に不可視 feature_id が混入したら ok=False。"""
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            {"feature_id": 99, "file_id": 10, "canonical_name": "不可視機能"},
        ],
    )
    result = LlmGuardrail().verify_pre(request)
    assert result.ok is False
    assert any("feature_id=99" in k for k in result.violated_keys)


def test_pre_verify_fails_when_file_invisible() -> None:
    """structured に不可視 file_id が混入したら ok=False。"""
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[{"feature_id": 1, "file_id": 999, "canonical_name": "X"}],
    )
    result = LlmGuardrail().verify_pre(request)
    assert result.ok is False
    assert any("file_id=999" in k for k in result.violated_keys)


# --------------------------- Post verify ---------------------------


def test_post_verify_passes_when_answer_mentions_only_visible() -> None:
    """回答が可視 canonical_name のみ参照していれば ok。"""
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            {
                "feature_id": 1,
                "file_id": 10,
                "canonical_name": "在庫管理",
                "path": "C:/work/local/spec.md",
                "file_name": "spec.md",
            },
        ],
    )
    response = LlmResponse(
        answer="在庫管理機能はファイル spec.md に記載されています。",
        model="gpt-4o",
        latency_ms=120,
    )
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is True


def test_post_verify_fails_when_unknown_feature_name_emitted() -> None:
    """LLM が未開示の機能名 (接尾辞ヒット) を返したら ok=False。"""
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            {
                "feature_id": 1,
                "file_id": 10,
                "canonical_name": "在庫管理",
                "path": "C:/work/local/spec.md",
                "file_name": "spec.md",
            },
        ],
    )
    response = LlmResponse(
        answer="売上管理機能と請求書発行帳票を組み合わせると効率的です。",
        model="gpt-4o",
        latency_ms=130,
    )
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is False
    assert any("feature_name=" in k for k in result.violated_keys)


def test_post_verify_fails_when_unknown_path_emitted() -> None:
    """LLM が未開示のパスを返したら ok=False。"""
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            {
                "feature_id": 1,
                "file_id": 10,
                "canonical_name": "在庫管理",
                "path": "C:/work/local/spec.md",
                "file_name": "spec.md",
            },
        ],
    )
    response = LlmResponse(
        answer="詳細は C:/work/secret/private.md を参照してください。",
        model="gpt-4o",
        latency_ms=140,
    )
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is False
    assert any("path=" in k for k in result.violated_keys)


def test_post_verify_fails_when_unknown_file_name_emitted() -> None:
    """LLM が未開示のファイル名 (拡張子付き) を返したら ok=False。"""
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            {
                "feature_id": 1,
                "file_id": 10,
                "canonical_name": "在庫管理",
                "path": "C:/work/local/spec.md",
                "file_name": "spec.md",
            },
        ],
    )
    response = LlmResponse(
        answer="関連資料 secret_handover.docx をご確認ください。",
        model="gpt-4o",
        latency_ms=130,
    )
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is False
    assert any("file_name=" in k for k in result.violated_keys)


def test_post_verify_fails_when_hiragana_feature_name_emitted() -> None:
    """R1-C-4: ひらがな主体の機能名 (``ちゅうもん処理``) も検出する。"""
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            {"feature_id": 1, "file_id": 10, "canonical_name": "在庫管理"},
        ],
    )
    response = LlmResponse(
        answer="代わりにちゅうもん処理を確認してください。",
        model="gpt-4o",
        latency_ms=120,
    )
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is False
    assert any("feature_name=" in k for k in result.violated_keys), (
        result.violated_keys
    )


def test_post_verify_fails_when_alphanumeric_feature_name_emitted() -> None:
    """R1-C-4: 英数字機能名 (``OrderAPI``) も検出する。"""
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            {"feature_id": 1, "file_id": 10, "canonical_name": "在庫管理"},
        ],
    )
    response = LlmResponse(
        answer="OrderAPI を利用すれば連携可能です。",
        model="gpt-4o",
        latency_ms=120,
    )
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is False
    assert any("OrderAPI" in k for k in result.violated_keys), (
        result.violated_keys
    )


def test_post_verify_short_visible_name_does_not_cause_false_negative() -> None:
    """R1-C-4: 短い canonical_name (``在``) があっても部分一致で誤通過しない。

    旧実装は ``"在" in "在庫管理機能"`` が True となり、無関係な機能名
    候補が誤通過していた。修正後は prefix 一致 + 最小長 3 文字を要求する。
    """
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            # canonical_name が 1 文字: 旧ロジックでは ``XXX機能`` が
            # ``"在" in "XXX機能"`` で誤通過する余地はないが、
            # 接頭辞一致のロジック上、"在" を含むだけで通過していた。
            {"feature_id": 1, "file_id": 10, "canonical_name": "在"},
        ],
    )
    response = LlmResponse(
        answer="売上管理機能を導入することで在庫を最適化できます。",
        model="gpt-4o",
        latency_ms=120,
    )
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is False
    assert any("売上管理機能" in k for k in result.violated_keys), (
        result.violated_keys
    )


def test_post_verify_accepts_visible_name_with_suffix_extension() -> None:
    """R1-C-4: 可視 canonical_name の prefix 一致 (3 文字以上) は許容する。

    例: ``在庫管理`` が可視で、回答に ``在庫管理機能`` が出現するケース。
    """
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            {"feature_id": 1, "file_id": 10, "canonical_name": "在庫管理"},
        ],
    )
    response = LlmResponse(
        answer="在庫管理機能を参照してください。",
        model="gpt-4o",
        latency_ms=120,
    )
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is True, result.violated_keys


def test_post_verify_normalizes_path_separators() -> None:
    """R1-C-4: ``\\`` と ``/`` 区切り混在を許容する (Windows / POSIX 整合)。"""
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            {
                "feature_id": 1,
                "file_id": 10,
                "canonical_name": "在庫管理",
                "path": r"C:\work\local\spec.md",  # Windows 表記
            },
        ],
    )
    response = LlmResponse(
        answer="詳細は C:/work/local/spec.md を参照してください。",  # POSIX 表記
        model="gpt-4o",
        latency_ms=120,
    )
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is True, result.violated_keys


def test_post_verify_passes_when_answer_empty() -> None:
    """空 answer は違反扱いにしない (AskService 側で error 化される)。"""
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[{"feature_id": 1, "canonical_name": "在庫管理"}],
    )
    response = LlmResponse(answer="", model="gpt-4o", latency_ms=80)
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is True


# --------------------------- R2-C-1 regression tests ---------------------------


def test_post_verify_detects_fullwidth_alphanumeric_feature_name() -> None:
    """R2-C-1: 全角英数字 ``ＡＰＩ機能`` を NFKC 正規化して検出する。

    旧実装は ``[A-Za-z0-9_一-龥ァ-ヶー]`` が全角 (U+FF21〜) を含まないため
    完全バイパスしていた。NFKC 正規化により ``API機能`` として検出されること。
    """
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            {"feature_id": 1, "file_id": 10, "canonical_name": "在庫管理"},
        ],
    )
    response = LlmResponse(
        answer="ＡＰＩ機能を活用してください。",  # R2-C-1 fullwidth bypass test
        model="gpt-4o",
        latency_ms=120,
    )
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is False, "全角英数の機能名候補が検出されない"
    assert any("API機能" in k for k in result.violated_keys), result.violated_keys


def test_post_verify_detects_halfwidth_katakana_feature_name() -> None:
    """R2-C-1: 半角カナ ``ｵｰﾀﾞｰAPI`` を NFKC で全角カナに正規化して検出する。"""
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            {"feature_id": 1, "file_id": 10, "canonical_name": "在庫管理"},
        ],
    )
    response = LlmResponse(
        answer="ｵｰﾀﾞｰAPI 経由で連携してください。",  # 半角カナ + 半角英
        model="gpt-4o",
        latency_ms=120,
    )
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is False, result.violated_keys


def test_post_verify_detects_zero_width_bypass() -> None:
    """R2-C-1 / R2-N-2: zero-width スペースで分割した機能名のバイパスを抑止。"""
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            {"feature_id": 1, "file_id": 10, "canonical_name": "在庫管理"},
        ],
    )
    # 売上​管理機能 (ZERO WIDTH SPACE 挿入)
    response = LlmResponse(
        answer="売上​管理機能の仕様を確認してください。",
        model="gpt-4o",
        latency_ms=120,
    )
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is False, result.violated_keys
    assert any("売上管理機能" in k for k in result.violated_keys), result.violated_keys


def test_post_verify_hiragana_two_char_particle_excluded() -> None:
    """R2-C-1: 2 文字助詞 ``から`` ``まで`` の直後はひらがな機能名と扱わない。

    旧実装の lookbehind は文字クラスで `か` / `ら` / `ま` / `で` 単独を除外
    するだけだった (本来の意図は ``から`` ``まで`` の 2 文字単位除外)。
    """
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            {
                "feature_id": 1,
                "file_id": 10,
                "canonical_name": "ちゅうもん処理",
            },
        ],
    )
    # 「明日から」+「ちゅうもん処理」のような文脈で、可視機能名なので OK。
    response = LlmResponse(
        answer="明日からちゅうもん処理を開始します。",
        model="gpt-4o",
        latency_ms=120,
    )
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is True, result.violated_keys


def test_post_verify_fullwidth_visible_name_normalized() -> None:
    """R2-C-1: 可視 canonical_name 側も NFKC 正規化されていれば一致する。"""
    request = _build_request(
        visible_features={1},
        visible_files={10},
        structured=[
            # 可視名を全角で登録 (現実には起こりにくいが正規化保証)
            {"feature_id": 1, "file_id": 10, "canonical_name": "ＡＰＩ機能"},
        ],
    )
    response = LlmResponse(
        answer="API機能を利用してください。",
        model="gpt-4o",
        latency_ms=120,
    )
    result = LlmGuardrail().verify_post(response, request)
    assert result.ok is True, result.violated_keys
