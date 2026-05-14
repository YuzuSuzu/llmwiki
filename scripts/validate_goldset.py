"""gold-set 自己検証スクリプト (T03 / NFR-Q-08 / NFR-S-20)。

tests/fixtures/classifier_goldset.yaml に対し以下を検証:
1. ファイル構造 (YAML 妥当性、必須キー存在)
2. dummy_only=true (実機能名が含まれていないこと、NFR-S-20 整合)
3. queries[] 件数が PoC 目標 (20 件) と整合
4. 各クエリの必須フィールド (id, category, query, split)
5. category 値の妥当性 (direct_search/alias/impact/archived/representative_file)
6. split 比率 (train ≈ 80%, eval ≈ 20%)
7. id の一意性
8. acceptance_criteria の必須閾値存在

実機実行不要、ローカルで完結。CI 統合可能。

使い方:
    python scripts/validate_goldset.py
    python scripts/validate_goldset.py --strict   # warning も fail 扱い
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

# ロギング (logging ルールに準拠、構造化 JSON は CI 統合時に拡張)
logger = logging.getLogger(__name__)

# 検証定数
EXPECTED_QUERY_COUNT = 20  # PoC 初版
VALID_CATEGORIES = frozenset(
    {"direct_search", "alias", "impact", "archived", "representative_file"}
)
VALID_SPLITS = frozenset({"train", "eval"})
TRAIN_RATIO_LOW = 0.70
TRAIN_RATIO_HIGH = 0.85
REQUIRED_QUERY_FIELDS = frozenset({"id", "category", "query", "split"})
REQUIRED_CRITERIA_KEYS = frozenset(
    {"ndcg_at_20", "mrr", "classifier_macro_f1", "ci_regression_threshold"}
)

# NFR-S-20: 機能名機密。gold-set には架空語彙のみ許容。
# 実機能名候補 (検出されたら警告)。PoC 中はダミー語彙のみのため空集合だが、
# 本番昇格時 (T21) に拡張する。
KNOWN_REAL_FEATURE_PATTERNS: tuple[str, ...] = ()


class ValidationError(RuntimeError):
    """gold-set 検証エラー (Critical)。"""


class ValidationWarning(RuntimeWarning):
    """gold-set 検証警告 (--strict で fail 扱い)。"""


def _load_yaml(path: Path) -> dict[str, Any]:
    """YAML を辞書として読み込む (ガード節)。"""
    if not path.exists():
        msg = f"gold-set ファイルが存在しません: {path}"
        raise ValidationError(msg)
    if path.stat().st_size == 0:
        msg = f"gold-set ファイルが空です: {path}"
        raise ValidationError(msg)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        msg = f"YAML 解析失敗: {exc}"
        raise ValidationError(msg) from exc
    if not isinstance(data, dict):
        msg = "gold-set のルートは dict であるべき"
        raise ValidationError(msg)
    return data


def _check_top_level(data: dict[str, Any]) -> list[str]:
    """トップレベル必須キー検証。"""
    issues: list[str] = []
    for key in ("version", "queries", "acceptance_criteria"):
        if key not in data:
            issues.append(f"必須キー欠落: {key}")
    if data.get("dummy_only") is not True:
        issues.append("dummy_only=true でなければならない (NFR-S-20)")
    return issues


def _check_queries(queries: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """queries[] 検証。Critical / Warning 別に返す。"""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(queries, list):
        errors.append("queries は配列であるべき")
        return errors, warnings

    if len(queries) != EXPECTED_QUERY_COUNT:
        warnings.append(
            f"queries 件数 {len(queries)} ≠ 期待 {EXPECTED_QUERY_COUNT}"
            " (本番昇格時に 50 件へ拡充)"
        )

    seen_ids: set[str] = set()
    split_counts: Counter[str] = Counter()
    category_counts: Counter[str] = Counter()

    for idx, q in enumerate(queries):
        if not isinstance(q, dict):
            errors.append(f"queries[{idx}] は dict であるべき")
            continue
        prefix = f"queries[{idx}] ({q.get('id', '?')})"

        # 必須フィールド
        missing = REQUIRED_QUERY_FIELDS - q.keys()
        if missing:
            errors.append(f"{prefix} 必須フィールド欠落: {sorted(missing)}")
            continue

        # id 一意性
        qid = q["id"]
        if qid in seen_ids:
            errors.append(f"{prefix} id 重複: {qid}")
        seen_ids.add(qid)

        # category 妥当性
        cat = q["category"]
        if cat not in VALID_CATEGORIES:
            errors.append(f"{prefix} category 不正: {cat}")
        else:
            category_counts[cat] += 1

        # split 妥当性
        split = q["split"]
        if split not in VALID_SPLITS:
            errors.append(f"{prefix} split 不正: {split}")
        else:
            split_counts[split] += 1

        # query 非空
        query_text = q["query"]
        if not isinstance(query_text, str) or not query_text.strip():
            errors.append(f"{prefix} query が空")

        # 実機能名混入チェック (NFR-S-20)
        for pattern in KNOWN_REAL_FEATURE_PATTERNS:
            if pattern in str(query_text):
                errors.append(f"{prefix} 実機能名疑い: {pattern!r}")

    # split 比率
    total = sum(split_counts.values())
    if total > 0:
        train_ratio = split_counts.get("train", 0) / total
        if not (TRAIN_RATIO_LOW <= train_ratio <= TRAIN_RATIO_HIGH):
            warnings.append(
                f"train 比率 {train_ratio:.2f} が推奨範囲外"
                f" [{TRAIN_RATIO_LOW}, {TRAIN_RATIO_HIGH}]"
            )

    # category 網羅
    missing_cats = VALID_CATEGORIES - set(category_counts.keys())
    if missing_cats:
        warnings.append(f"未使用カテゴリ: {sorted(missing_cats)}")

    return errors, warnings


def _check_acceptance(criteria: dict[str, Any]) -> list[str]:
    """acceptance_criteria 検証。"""
    issues: list[str] = []
    missing = REQUIRED_CRITERIA_KEYS - criteria.keys()
    if missing:
        issues.append(f"acceptance_criteria 欠落: {sorted(missing)}")
    # 値域チェック
    if criteria.get("ndcg_at_20", 0) < 0.5:
        issues.append("ndcg_at_20 閾値が低すぎる")
    if criteria.get("classifier_macro_f1", 0) < 0.5:
        issues.append("classifier_macro_f1 閾値が低すぎる")
    return issues


def validate(goldset_path: Path, *, strict: bool = False) -> int:
    """gold-set を検証し、終了コードを返す。

    Returns:
        0: 検証 OK
        1: Critical エラー検出
        2: Warning 検出 (--strict 時のみ非ゼロ)
    """
    logger.info("Validating gold-set: %s", goldset_path)
    data = _load_yaml(goldset_path)

    errors: list[str] = []
    warnings: list[str] = []

    errors.extend(_check_top_level(data))

    queries = data.get("queries", [])
    q_errors, q_warnings = _check_queries(queries)
    errors.extend(q_errors)
    warnings.extend(q_warnings)

    criteria = data.get("acceptance_criteria", {})
    if isinstance(criteria, dict):
        errors.extend(_check_acceptance(criteria))

    # サマリ出力 (logging 経由、構造化)
    for err in errors:
        logger.error("[ERROR] %s", err)
    for warn in warnings:
        logger.warning("[WARN] %s", warn)

    print(f"\n=== gold-set 検証結果: {goldset_path.name} ===")
    print(f"  queries: {len(queries)}")
    print(f"  errors:   {len(errors)}")
    print(f"  warnings: {len(warnings)}")
    if errors:
        print("\nCritical errors:")
        for err in errors:
            print(f"  [ERR] {err}")
        return 1
    if warnings and strict:
        print("\nWarnings (strict mode = fail):")
        for warn in warnings:
            print(f"  [WARN] {warn}")
        return 2
    if warnings:
        print("\nWarnings (informational):")
        for warn in warnings:
            print(f"  [WARN] {warn}")
    print("\n[PASS] gold-set 検証 OK")
    return 0


def main() -> int:
    """エントリポイント。"""
    parser = argparse.ArgumentParser(description="gold-set 自己検証 (T03)")
    parser.add_argument(
        "--path",
        type=Path,
        default=Path("tests/fixtures/classifier_goldset.yaml"),
        help="gold-set YAML パス",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="warning も fail 扱い (CI 統合時に推奨)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    try:
        return validate(args.path, strict=args.strict)
    except ValidationError as exc:
        logger.error("Validation failed: %s", exc)
        print(f"\n❌ {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
