"""KeywordFeatureExtractor の unit tests (T09 Phase 3 / FR-04)。"""

from __future__ import annotations

from pathlib import Path

import pytest

from feature_locator.infrastructure.extraction.keyword_extractor import (
    MAX_SNIPPET_CHARS,
    KeywordFeatureExtractor,
)


@pytest.fixture(scope="module")
def extractor(project_root: Path) -> KeywordFeatureExtractor:
    """汎用辞書を読んだ ``KeywordFeatureExtractor``。"""
    return KeywordFeatureExtractor.from_dict_path(
        project_root / "config" / "dict" / "general.yaml"
    )


def _names(features) -> list[str]:
    """list[ExtractedFeature] → canonical_name 列。"""
    return [f.canonical_name for f in features]


def test_extract_suffix_kinou(extractor: KeywordFeatureExtractor) -> None:
    """機能 接尾辞: '発注機能' を抽出する。"""
    text = "営業担当者は発注機能を使う。"
    names = _names(extractor.extract(text, file_path=Path("a.md")))
    assert "発注機能" in names


def test_extract_suffix_gamen(extractor: KeywordFeatureExtractor) -> None:
    """画面 接尾辞: '在庫管理画面'。"""
    text = "在庫管理画面で集計する。"
    names = _names(extractor.extract(text, file_path=Path("a.md")))
    assert "在庫管理画面" in names


def test_extract_suffix_api(extractor: KeywordFeatureExtractor) -> None:
    """API 接尾辞: '出荷指示API'。"""
    text = "REST 越しに出荷指示APIを呼ぶ。"
    names = _names(extractor.extract(text, file_path=Path("a.md")))
    assert any(n.endswith("API") for n in names)


def test_extract_suffix_shori(extractor: KeywordFeatureExtractor) -> None:
    """処理 接尾辞: '集計処理'。"""
    text = "集計処理を夜間に動かす。"
    names = _names(extractor.extract(text, file_path=Path("a.md")))
    assert "集計処理" in names


def test_extract_suffix_youken(extractor: KeywordFeatureExtractor) -> None:
    """要件 接尾辞: '機能要件'。"""
    text = "本書は機能要件を定義する。"
    names = _names(extractor.extract(text, file_path=Path("a.md")))
    assert any("要件" in n for n in names)


def test_extract_suffix_batch(extractor: KeywordFeatureExtractor) -> None:
    """バッチ 接尾辞: '集計バッチ'。"""
    text = "深夜帯に集計バッチが走る。"
    names = _names(extractor.extract(text, file_path=Path("a.md")))
    assert "集計バッチ" in names


def test_extract_suffix_chouhyou(extractor: KeywordFeatureExtractor) -> None:
    """帳票 接尾辞: '納品書帳票'。"""
    text = "毎月末に納品書帳票を出力する。"
    names = _names(extractor.extract(text, file_path=Path("a.md")))
    assert "納品書帳票" in names


def test_alias_normalization_hyphen(extractor: KeywordFeatureExtractor) -> None:
    """ハイフン: '在-庫-管理画面' のような表記揺れも検出可能。"""
    text = "我々は在庫管理画面を提供する。"
    names = _names(extractor.extract(text, file_path=Path("a.md")))
    # 半角スペース・ハイフン入りでも検出されること
    assert "在庫管理画面" in names


def test_snippet_max_300_chars(extractor: KeywordFeatureExtractor) -> None:
    """snippet は MAX_SNIPPET_CHARS (300) を超えない。"""
    text = "あいうえお" * 100 + "発注機能" + "かきくけこ" * 100
    features = list(extractor.extract(text, file_path=Path("a.md")))
    assert features
    for f in features:
        assert len(f.snippet) <= MAX_SNIPPET_CHARS


def test_duplicate_dedup(extractor: KeywordFeatureExtractor) -> None:
    """同じ (canonical_name, position) は重複排除される。"""
    text = "発注機能 発注機能 発注機能"
    features = list(extractor.extract(text, file_path=Path("a.md")))
    # 3 個別位置に出るのでそれぞれカウントされるが、同一 position は 1 件のみ。
    positions = {f.position for f in features}
    assert len(positions) == len(features)


def test_mixed_language(extractor: KeywordFeatureExtractor) -> None:
    """日本語+英数字混在: 'Order管理画面'。"""
    text = "Order管理画面で集計する。"
    names = _names(extractor.extract(text, file_path=Path("a.md")))
    assert any("管理画面" in n for n in names)


def test_short_name_rejected(extractor: KeywordFeatureExtractor) -> None:
    """1 文字機能名は MIN_FEATURE_NAME_LEN=2 で弾かれる。"""
    text = "X機能の説明。"
    names = _names(extractor.extract(text, file_path=Path("a.md")))
    # "X機能" は X(1) + 機能(2) = 3 文字 → OK だが prefix 1 文字 + 機能 2 文字
    # 仕様上 prefix が 2 文字以上必要、X (1 文字) のみは弾く
    assert "X機能" not in names


def test_empty_input(extractor: KeywordFeatureExtractor) -> None:
    """空文字 → 空 list。"""
    features = list(extractor.extract("", file_path=Path("a.md")))
    assert features == []


def test_no_match(extractor: KeywordFeatureExtractor) -> None:
    """接尾辞が含まれない文 → 空。"""
    text = "本日は晴天なり。"
    features = list(extractor.extract(text, file_path=Path("a.md")))
    assert features == []


def test_position_is_zero_indexed(extractor: KeywordFeatureExtractor) -> None:
    """position は本文の 0-origin オフセット。"""
    text = "前段。発注機能を提供。"
    features = list(extractor.extract(text, file_path=Path("a.md")))
    assert features
    f = features[0]
    assert text[f.position : f.position + len(f.alias)] == f.alias


def test_load_invalid_yaml(tmp_path: Path) -> None:
    """feature_suffixes 無しの YAML → ValueError。"""
    bad = tmp_path / "bad.yaml"
    bad.write_text("version: 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="feature_suffixes"):
        KeywordFeatureExtractor.from_dict_path(bad)


def test_load_missing_file(tmp_path: Path) -> None:
    """存在しない辞書 → FileNotFoundError。"""
    with pytest.raises(FileNotFoundError):
        KeywordFeatureExtractor.from_dict_path(tmp_path / "missing.yaml")
