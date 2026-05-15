"""品質指標再校正スクリプト (T21 Phase 9 / NFR-O-05、Round 2 DR 修正版)。

gold-set (``tests/fixtures/classifier_goldset.yaml``) を入力として、
**本番の SearchService** を呼出し、現実の検索結果を評価する。

計算指標:
    - nDCG@20 (Normalized Discounted Cumulative Gain at 20)
    - F1 (macro per-query binary F1 @ 20、Round 2 C-6 明示)
    - alias_recall: expected_alias_hits の各 alias から canonical 解決を独立評価
    - mAP (mean Average Precision、per-query AP の macro 平均)
    - Bootstrap 95% CI (各指標、resamples=1000、CI 幅 > 0.2 で indeterminate)
    - paired Wilcoxon signed-rank (n<30 の小標本における代替判定経路、片側 greater)

Round 2 DR 修正点:
    - C-1: ``tests.benchmark.metrics`` への依存を撤去し、
      ``feature_locator.calibration.stats`` から bootstrap_ci / paired_wilcoxon を
      import するよう逆転。本番環境で tests/ が無くても CLI が動作する。
    - C-2 / M-1: CI 幅 > 0.2 で ``indeterminate=True`` + ``reason="ci_too_wide"``、
      n<30 で ``small_sample=True`` を payload に含める。pass_overall は
      indeterminate のとき強制 False。
    - C-5: paired_wilcoxon(observations, target_value, alternative="greater") を
      補助判定として全指標に付与。
    - C-6: F1 / mAP の binary relevance @20 を docstring に明示。
    - M-3: bootstrap_ci に ``paired=True`` を渡し置換なし再標本化を使用。
    - M-6 (CLI): audit_log への calibrate_quality 記録は ``feature_locator.cli``
      側で呼び出す (本ファイルは指標計算に専念、I/O 副作用を最小化)。
    - M-7: ``classifier_macro_f1`` と ``f1`` の競合キーを排他に変更
      (両方存在で ValueError)。

下方互換: Round 1 で公開した CLI フラグ / JSON スキーマ ``v1.0`` は維持し、
``ci`` payload に追加フィールドを増やす形で進化する (``schema_version`` は
``v1.1`` に bump)。

使い方:
    python scripts/calibrate_quality.py
    python scripts/calibrate_quality.py --dry-run
    python scripts/calibrate_quality.py --profile medium --strict
    python scripts/calibrate_quality.py --output state/calibration/run.json
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import time
import unicodedata
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

# ----------------------------------------------------------------------------
# NFR-O-05 デフォルト閾値 (gold-set YAML 不在時のフォールバック)
# ----------------------------------------------------------------------------

#: ランキング深さ上限 (nDCG@K の K)。
RANK_K: int = 20

#: 出力 JSON のスキーマバージョン (scripts/schemas/calibration_v1.json)。
#: Round 2 DR で ci payload を拡張 (indeterminate / paired_wilcoxon) したため 1.1。
SCHEMA_VERSION: str = "1.1"

#: フォールバック閾値 (YAML acceptance_criteria が無い場合のみ使用)。
_FALLBACK_TARGETS: dict[str, float] = {
    "ndcg_at_20": 0.85,
    "f1": 0.85,
    "alias_recall": 0.90,
    "map": 0.85,
}


# ----------------------------------------------------------------------------
# データクラス
# ----------------------------------------------------------------------------


@dataclass(frozen=True)
class GoldQuery:
    """gold-set 1 件分。"""

    id: str
    category: str
    query: str
    expected_features: tuple[str, ...] = ()
    expected_alias_hits: tuple[str, ...] = ()
    split: str = "train"


@dataclass
class CalibrationReport:
    """校正結果 1 セッション分。"""

    schema_version: str
    goldset_path: str
    timestamp_utc: str
    total_queries: int
    ndcg_at_20: float
    f1: float
    alias_recall: float
    map_score: float
    per_category: dict[str, dict[str, float]] = field(default_factory=dict)
    nfr_targets: dict[str, float] = field(default_factory=dict)
    pass_overall: bool = False
    profile: str = "light"
    dry_run: bool = False
    search_backend: str = "search_service"
    ci: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """JSON 化 (ネスト型対応)。"""
        return asdict(self)


# ----------------------------------------------------------------------------
# gold-set ローダ + 閾値ローダ
# ----------------------------------------------------------------------------


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"goldset not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("goldset YAML must be a mapping at top level")
    return data


def load_goldset(path: Path) -> list[GoldQuery]:
    """gold-set YAML から ``GoldQuery`` リストを返す。"""
    data = _load_yaml(path)
    if "queries" not in data:
        raise ValueError("goldset must contain top-level 'queries' list")
    out: list[GoldQuery] = []
    for q in data["queries"]:
        out.append(
            GoldQuery(
                id=str(q["id"]),
                category=str(q["category"]),
                query=str(q["query"]),
                expected_features=tuple(q.get("expected_features", ())),
                expected_alias_hits=tuple(q.get("expected_alias_hits", ())),
                split=str(q.get("split", "train")),
            )
        )
    return out


def load_acceptance_targets(path: Path) -> dict[str, float]:
    """gold-set YAML ``acceptance_criteria`` を NFR 閾値辞書として返す (C-5/N-3)。

    Round 2 M-7: ``classifier_macro_f1`` と ``f1`` の同時存在を **拒否**する
    (排他必須)。``classifier_macro_f1`` は Round 1 互換のため引き続き読込可だが、
    ``f1`` が同居する場合は ValueError を送出して SSOT 違反を顕在化させる。
    """
    data = _load_yaml(path)
    raw = data.get("acceptance_criteria")
    out: dict[str, float] = dict(_FALLBACK_TARGETS)
    if isinstance(raw, dict):
        if "classifier_macro_f1" in raw and "f1" in raw:
            raise ValueError(
                "acceptance_criteria: both 'classifier_macro_f1' and 'f1' present; "
                "use only one (SSOT, Round 2 M-7)"
            )
        if "ndcg_at_20" in raw:
            out["ndcg_at_20"] = float(raw["ndcg_at_20"])
        if "classifier_macro_f1" in raw:
            logger.warning(
                "acceptance_criteria.classifier_macro_f1 is deprecated; "
                "rename to 'f1' (Round 2 M-7)"
            )
            out["f1"] = float(raw["classifier_macro_f1"])
        if "f1" in raw:
            out["f1"] = float(raw["f1"])
        if "alias_recall" in raw:
            out["alias_recall"] = float(raw["alias_recall"])
        if "map" in raw:
            out["map"] = float(raw["map"])
    return out


def build_goldset_alias_map(queries: Iterable[GoldQuery]) -> dict[str, list[str]]:
    """canonical_name → alias 列マップを gold-set から作る (corpus seed 用)。"""
    out: dict[str, list[str]] = {}
    for q in queries:
        if not q.expected_features:
            continue
        canonical = q.expected_features[0]
        out.setdefault(canonical, [])
        for alias in q.expected_alias_hits:
            if alias and alias not in out[canonical]:
                out[canonical].append(alias)
    return out


def _normalize(text: str) -> str:
    """NFKC + lowercase (gold-set 整合用)。"""
    return unicodedata.normalize("NFKC", text).lower()


# ----------------------------------------------------------------------------
# 指標計算 (ranking + relevance)
# ----------------------------------------------------------------------------


def _dcg(relevances: list[float]) -> float:
    return sum(rel / math.log2(i + 2) for i, rel in enumerate(relevances))


def ndcg_at_k(
    ranking: list[str], relevant: set[str], k: int = RANK_K
) -> float:
    """nDCG@k (binary relevance、normalized)。"""
    if not relevant:
        return 0.0
    rels = [1.0 if name in relevant else 0.0 for name in ranking[:k]]
    dcg = _dcg(rels)
    ideal_count = min(len(relevant), k)
    idcg = _dcg([1.0] * ideal_count)
    value = (dcg / idcg) if idcg > 0 else 0.0
    # Sanity: nDCG は 0..1 で閉じる
    if value > 1.0 + 1e-9:
        raise AssertionError(f"nDCG must be <= 1.0, got {value}")
    return min(value, 1.0)


def precision_recall_f1(
    ranking: list[str], relevant: set[str], k: int = RANK_K
) -> tuple[float, float, float]:
    """per-query binary precision/recall/F1 @k (Round 2 C-6 明示)。

    binary relevance: ``relevant`` set への in/out で 0/1 を割り当てる。
    macro 集計は呼び出し側 (``calibrate``) で各 query の F1 を単純平均することで
    実現する (= macro-F1)。
    """
    if not relevant:
        return 0.0, 0.0, 0.0
    top = ranking[:k]
    hit = sum(1 for n in top if n in relevant)
    prec = hit / max(1, len(top))
    rec = hit / len(relevant)
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    return prec, rec, f1


def average_precision(ranking: list[str], relevant: set[str]) -> float:
    """per-query AP (Round 2 C-6 明示)。

    binary relevance AP: ``relevant`` に含まれる canonical を順位順に拾い、
    cumulative precision を ``len(relevant)`` で割る。複数正解の早期回収を
    評価する。mAP は呼び出し側で AP の単純平均 (= macro mAP) で算出する。
    """
    if not relevant:
        return 0.0
    score = 0.0
    hits = 0
    for i, name in enumerate(ranking, start=1):
        if name in relevant:
            hits += 1
            score += hits / i
    return score / len(relevant)


# ----------------------------------------------------------------------------
# 検索バックエンド (本番 SearchService) と alias_recall (M-1)
# ----------------------------------------------------------------------------


def _resolve_ranking_via_search(
    search_callable: Any, query: str, k: int = RANK_K
) -> list[str]:
    """``SearchService.search`` を呼んで canonical_name のランキングを返す。"""
    hits = search_callable(query, limit=k, offset=0, visible_file_ids=None)
    names: list[str] = []
    for h in hits:
        name = getattr(h, "canonical_name", None) or (
            h.get("canonical_name") if isinstance(h, dict) else None
        )
        if name:
            names.append(str(name))
    return names


def _resolve_canonical_via_alias_table(
    engine: Any, alias: str
) -> set[str]:
    """``feature_aliases`` テーブルから alias → canonical_name 集合を取る (M-1)。

    検索を介さず alias テーブル直接ヒットで解決し、alias 展開機能 (FR-09) の
    純粋な品質を測る。マッチは NFKC + lower 正規化で大文字小文字/全半角揺れを吸収。
    """
    from sqlalchemy import text as _text

    norm = _normalize(alias)
    with engine.connect() as conn:
        rows = conn.execute(
            _text(
                "SELECT fa.alias, f.canonical_name "
                "FROM feature_aliases fa "
                "JOIN features f ON f.feature_id = fa.feature_id"
            )
        ).fetchall()
    out: set[str] = set()
    for stored_alias, canonical in rows:
        if _normalize(str(stored_alias)) == norm:
            out.add(str(canonical))
    return out


def alias_recall_for_query(
    query: GoldQuery,
    *,
    engine: Any | None,
    search_callable: Any | None,
) -> float:
    """alias 系クエリの recall: expected_alias_hits 各々で canonical 解決成功率。

    M-1 対応: expected_alias_hits を 1 件ずつ評価する。
        - engine 与えられ feature_aliases にあるか直接照会
        - なければ SearchService で top-K に canonical が出るかで判定
    解決成功した alias 数 / expected_alias_hits 件数。
    """
    aliases = list(query.expected_alias_hits)
    if not aliases:
        return 1.0  # vacuous: 評価対象外
    expected_canon = {_normalize(f) for f in query.expected_features}
    if not expected_canon:
        return 0.0
    hits = 0
    for alias in aliases:
        resolved: set[str] = set()
        # 1) alias テーブル直接
        if engine is not None:
            try:
                resolved |= {
                    _normalize(c)
                    for c in _resolve_canonical_via_alias_table(engine, alias)
                }
            except Exception as exc:  # pragma: no cover - 異常時のみ
                logger.warning(
                    "alias table lookup failed for %r: %s", alias, exc
                )
        # 2) 検索フォールバック (alias テーブルに無くても検索で解決可能なら OK)
        if not resolved and search_callable is not None:
            try:
                names = _resolve_ranking_via_search(search_callable, alias, k=RANK_K)
                resolved |= {_normalize(n) for n in names}
            except Exception as exc:
                logger.warning("search fallback failed for %r: %s", alias, exc)
        if expected_canon & resolved:
            hits += 1
    return hits / len(aliases)


# ----------------------------------------------------------------------------
# メイン校正処理
# ----------------------------------------------------------------------------


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _attach_bootstrap_ci(
    values_map: dict[str, list[float]],
    targets: dict[str, float],
) -> tuple[dict[str, Any], list[str], bool]:
    """各指標値列に Bootstrap CI + paired Wilcoxon を計算する (Round 2 C-2/C-5/M-1)。

    Returns:
        - ci_payload: 各指標ごとの ``{ci, wilcoxon, ...}`` dict + ``bootstrap_samples``。
        - extra_warnings: indeterminate / 小標本警告など calibrate へ伝搬する文字列列。
        - any_indeterminate: いずれかの主要指標が ``indeterminate=True`` のとき True。
    """
    # Round 2 C-1: src 経由 import に変更。tests/ ディレクトリへの依存を解消。
    from feature_locator.calibration.stats import (
        CI_WIDE_THRESHOLD,
        bootstrap_ci,
        paired_wilcoxon,
    )

    # 指標名 → acceptance_criteria キー対応表
    target_keys: dict[str, str] = {
        "ndcg_at_20": "ndcg_at_20",
        "f1": "f1",
        "alias_recall": "alias_recall",
        "map_score": "map",
    }
    ci_payload: dict[str, Any] = {
        "bootstrap_samples": 0,
        "ci_wide_threshold": CI_WIDE_THRESHOLD,
    }
    extra_warnings: list[str] = []
    any_indeterminate = False
    for key, vals in values_map.items():
        # Round 2 M-3: paired=True で置換なし再標本化を採用 (gold-set query 依存性保持)。
        ci = bootstrap_ci(vals, paired=True)
        entry: dict[str, Any] = ci.to_dict()
        # Round 2 C-5: 小標本判定用 Wilcoxon (alternative=greater)
        target_value = targets.get(target_keys.get(key, ""), 0.0)
        if vals:
            test = paired_wilcoxon(vals, target_value, alternative="greater")
            entry["wilcoxon"] = test.to_dict()
        if ci.indeterminate:
            any_indeterminate = True
            extra_warnings.append(
                f"indeterminate_ci:{key}:width={ci.width:.3f}:"
                f"reason={ci.reason or 'unknown'}"
            )
        ci_payload[key] = entry
        ci_payload["bootstrap_samples"] = ci.samples
    return ci_payload, extra_warnings, any_indeterminate


def calibrate(
    queries: list[GoldQuery],
    *,
    goldset_path: Path,
    targets: dict[str, float],
    search_callable: Any | None,
    engine: Any | None = None,
    profile: str = "light",
    dry_run: bool = False,
) -> CalibrationReport:
    """gold-set を流し込み、全指標を計算して ``CalibrationReport`` を返す。

    Args:
        queries: gold-set。
        goldset_path: gold-set path (レポートに記録)。
        targets: 閾値辞書 (YAML acceptance_criteria 由来)。
        search_callable: ``SearchService.search`` 互換 callable。
            ``None`` の場合は dry_run と見なし全 ranking を空に保つ。
        engine: alias_recall の alias テーブル参照用。
        profile: 計測プロファイル (light/medium/heavy)、レポート記録のみ。
        dry_run: ``True`` でファイル書出を抑制する (CLI 統合用フラグ伝達)。
    """
    ndcg_list: list[float] = []
    ap_list: list[float] = []
    f1_list: list[float] = []
    alias_recalls: list[float] = []
    per_cat: dict[str, list[float]] = {}
    warnings: list[str] = []

    rankable_categories = {"direct_search", "alias", "archived"}
    backend = "search_service" if search_callable is not None else "poc_in_memory_dry"

    for q in queries:
        ranking: list[str] = []
        if search_callable is not None:
            try:
                ranking = _resolve_ranking_via_search(search_callable, q.query, RANK_K)
            except Exception as exc:
                logger.warning("search failed for query=%r: %s", q.query, exc)
                warnings.append(f"search_failed:{q.id}:{exc.__class__.__name__}")
        relevant = set(q.expected_features)

        if q.category in rankable_categories and relevant:
            ndcg = ndcg_at_k(ranking, relevant, k=RANK_K)
            _, _, f1 = precision_recall_f1(ranking, relevant, k=RANK_K)
            ap = average_precision(ranking, relevant)
            ndcg_list.append(ndcg)
            ap_list.append(ap)
            f1_list.append(f1)
            per_cat.setdefault(q.category, []).append(ndcg)
        else:
            per_cat.setdefault(q.category, [])

        if q.category == "alias":
            alias_recalls.append(
                alias_recall_for_query(
                    q, engine=engine, search_callable=search_callable
                )
            )

    ndcg_overall = _mean(ndcg_list)
    f1_overall = _mean(f1_list)
    alias_recall_overall = _mean(alias_recalls) if alias_recalls else 1.0
    map_overall = _mean(ap_list)

    # Sanity: 全指標が物理的に 1.0 を超えないこと (C-1 リーク再発防止)
    for label, val in (
        ("ndcg", ndcg_overall),
        ("f1", f1_overall),
        ("alias_recall", alias_recall_overall),
        ("map", map_overall),
    ):
        if val > 1.0 + 1e-9:
            raise AssertionError(f"{label} must be <= 1.0, got {val}")

    per_category: dict[str, dict[str, float]] = {
        cat: {
            "count": float(len(vals)),
            "ndcg_at_20_mean": round(_mean(vals), 4),
        }
        for cat, vals in per_cat.items()
    }

    pass_overall = (
        ndcg_overall >= targets["ndcg_at_20"]
        and f1_overall >= targets["f1"]
        and alias_recall_overall >= targets["alias_recall"]
        and map_overall >= targets["map"]
    )

    # Bootstrap CI + paired Wilcoxon (Round 2 C-2/C-5/M-1/M-3)
    ci_payload, ci_warnings, any_indeterminate = _attach_bootstrap_ci(
        {
            "ndcg_at_20": ndcg_list,
            "f1": f1_list,
            "alias_recall": alias_recalls,
            "map_score": ap_list,
        },
        targets,
    )
    warnings.extend(ci_warnings)

    # Round 2 M-1: いずれかの CI が幅過大なら pass_overall を強制 False。
    if any_indeterminate and pass_overall:
        pass_overall = False
        warnings.append(
            "pass_overall_forced_false: CI 幅過大 (>0.2) の指標があるため、"
            "点推定値が閾値を上回っても本番昇格判定は indeterminate 扱い (Round 2 M-1)。"
        )

    # サンプル数警告 (C-5)
    rankable_count = len(ndcg_list)
    if rankable_count < 30:
        warnings.append(
            f"small_sample: rankable_count={rankable_count} < 30; "
            "Bootstrap 95% CI が広くなるため gold-set の拡充を推奨 (NFR-O-05)。"
        )

    report = CalibrationReport(
        schema_version=SCHEMA_VERSION,
        goldset_path=str(goldset_path),
        timestamp_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        total_queries=len(queries),
        ndcg_at_20=round(ndcg_overall, 4),
        f1=round(f1_overall, 4),
        alias_recall=round(alias_recall_overall, 4),
        map_score=round(map_overall, 4),
        per_category=per_category,
        nfr_targets={
            "ndcg_at_20": targets["ndcg_at_20"],
            "f1": targets["f1"],
            "alias_recall": targets["alias_recall"],
            "map": targets["map"],
        },
        pass_overall=pass_overall,
        profile=profile,
        dry_run=dry_run,
        search_backend=backend,
        ci=ci_payload,
        warnings=warnings,
    )
    return report


def _default_output_path() -> Path:
    """``state/calibration/quality_YYYYMMDD.json``。"""
    stamp = time.strftime("%Y%m%d")
    return Path("state/calibration") / f"quality_{stamp}.json"


def write_report(report: CalibrationReport, out_path: Path) -> None:
    """``CalibrationReport`` を JSON で書き出す。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    logger.info("calibration report written: %s", out_path)


# ----------------------------------------------------------------------------
# CLI: SearchService 統合
# ----------------------------------------------------------------------------


def _bind_search_callable(
    db_path: Path | None,
) -> tuple[Any | None, Any | None]:
    """``SearchService`` を解決して search callable と engine を返す。

    db_path が ``None`` で existing index DB が見つからない場合は ``(None, None)``
    を返し、calibrate 側で dry-run 扱いになる。
    """
    if db_path is None or not Path(db_path).exists():
        return None, None
    try:
        from feature_locator.application.search.search_service import (
            search_service_from_db_path,
        )
        from feature_locator.db.connection import create_app_engine
    except ImportError as exc:
        logger.warning("SearchService import failed: %s", exc)
        return None, None
    try:
        service = search_service_from_db_path(str(db_path))
        engine = create_app_engine(str(db_path))
        return service.search, engine
    except Exception as exc:
        logger.warning("SearchService bind failed for %s: %s", db_path, exc)
        return None, None


def main(argv: list[str] | None = None) -> int:
    """エントリポイント。

    Returns:
        0: pass、1: 目標未達 (--strict 時のみ非ゼロ)、2: I/O / 構造エラー。
    """
    parser = argparse.ArgumentParser(description="NFR-O-05 quality calibration (T21)")
    parser.add_argument(
        "--goldset",
        type=Path,
        default=Path("tests/fixtures/classifier_goldset.yaml"),
        help="gold-set YAML パス",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="出力 JSON パス (省略時 state/calibration/quality_YYYYMMDD.json)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="NFR-O-05 目標未達で exit 1",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help=(
            "本番 SearchService 対象 DB (指定なければ "
            "FL_INDEX_DB 環境変数 → default index path の順)"
        ),
    )
    parser.add_argument(
        "--profile",
        choices=["light", "medium", "heavy"],
        default="light",
        help="計測プロファイル (レポート記録のみ)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="出力 JSON を書き出さない (CI dry validation 用)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    try:
        queries = load_goldset(args.goldset)
        targets = load_acceptance_targets(args.goldset)
    except (FileNotFoundError, ValueError) as exc:
        logger.error("failed to load goldset: %s", exc)
        return 2

    # SearchService bind: --db > FL_INDEX_DB > default
    db_path: Path | None = args.db
    if db_path is None:
        import os

        env_db = os.environ.get("FL_INDEX_DB")
        if env_db:
            db_path = Path(env_db)
    search_callable, engine = _bind_search_callable(db_path)

    report = calibrate(
        queries,
        goldset_path=args.goldset,
        targets=targets,
        search_callable=search_callable,
        engine=engine,
        profile=args.profile,
        dry_run=args.dry_run,
    )
    out_path = args.output or _default_output_path()
    if args.dry_run:
        logger.info("dry-run: skip writing %s", out_path)
    else:
        write_report(report, out_path)

    # サマリ (N-2: print → logger)
    logger.info("quality_calibration_summary", extra={"summary": report.to_dict()})
    logger.info(
        "calibrate-quality: goldset=%s queries=%d nDCG=%.4f F1=%.4f "
        "alias_recall=%.4f mAP=%.4f pass=%s output=%s",
        args.goldset,
        report.total_queries,
        report.ndcg_at_20,
        report.f1,
        report.alias_recall,
        report.map_score,
        report.pass_overall,
        out_path,
    )

    if args.strict and not report.pass_overall:
        logger.error("NFR-O-05 calibration failed (strict mode)")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
