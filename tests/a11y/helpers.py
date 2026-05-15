"""axe-core 実行 helper (T19 Phase 9)。

責務:
    - axe-core JS バンドルを ``node_modules/axe-core/axe.min.js`` から
      ロードし、Playwright Page に注入する。
    - ``axe.run`` を WCAG 2.1 AA 設定で実行し、結果を構造化 dict で返す。
    - violations を severity (critical / serious / moderate / minor) で
      分類し、テスト失敗時に読みやすいレポート文字列を生成する。

設計方針:
    - 外部 CDN 一切不可 (T17 で CSP ``script-src 'self'`` 厳格化)。
    - axe-core は npm 経由のローカル成果物を ``content=`` で inline 注入
      するため、ターゲット Web アプリ側に何ら変更を加えない。
    - 重大度別 (impact) で集計し、Critical / Serious のみテストを失敗させる
      (Moderate / Minor は WCAG 2.1 AA 必須要件外として warning 化)。

出典:
    - https://github.com/dequelabs/axe-core (Apache-2.0)
    - WCAG 2.1 AA: ``wcag2a, wcag2aa, wcag21a, wcag21aa``
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    # Playwright は optional dependency 扱い (conftest が skip 制御する)
    from playwright.sync_api import Page as _PlaywrightPage
else:
    _PlaywrightPage = Any  # type: ignore[misc, assignment]

# WCAG 2.1 AA を網羅する axe-core tag セット
WCAG_AA_TAGS: tuple[str, ...] = ("wcag2a", "wcag2aa", "wcag21a", "wcag21aa")

# テストを失敗させる impact レベル (T19 の MVP 完了条件)
BLOCKING_IMPACTS: frozenset[str] = frozenset({"critical", "serious"})


def axe_script_path(project_root: Path) -> Path:
    """``node_modules/axe-core/axe.min.js`` の絶対パスを返す。

    Raises:
        FileNotFoundError: npm ci 未実行などで axe-core が存在しない場合。
    """
    p = project_root / "node_modules" / "axe-core" / "axe.min.js"
    if not p.is_file():
        raise FileNotFoundError(f"axe-core not found at {p}. Run 'npm ci' first.")
    return p


@dataclass(frozen=True)
class AxeReport:
    """axe.run() 結果の最小構造化表現。

    Notes:
        ``run_axe`` は ``resultTypes=["violations", "incomplete"]`` を指定するため、
        axe-core 仕様により ``passes`` / ``inapplicable`` は常に空配列で返る。
        本 dataclass はそのため violations / incomplete のみ保持し、テストの
        合否判定・レポート生成に必要なフィールドのみ公開する (T19 DR C-2)。
    """

    violations: list[dict[str, Any]] = field(default_factory=list)
    incomplete: list[dict[str, Any]] = field(default_factory=list)

    def by_impact(self) -> dict[str, list[dict[str, Any]]]:
        """violations を impact (critical/serious/moderate/minor) で集約。"""
        buckets: dict[str, list[dict[str, Any]]] = {
            "critical": [],
            "serious": [],
            "moderate": [],
            "minor": [],
        }
        for v in self.violations:
            impact = (v.get("impact") or "minor").lower()
            buckets.setdefault(impact, []).append(v)
        return buckets

    def blocking_count(self) -> int:
        """Critical / Serious の合計件数。テスト失敗判定に利用する。"""
        b = self.by_impact()
        return len(b.get("critical", [])) + len(b.get("serious", []))

    def pretty(self, max_items: int = 10) -> str:
        """失敗メッセージ向けの短いレポート文字列を生成する。"""
        if not self.violations:
            return "no axe violations"
        lines: list[str] = []
        by = self.by_impact()
        for impact in ("critical", "serious", "moderate", "minor"):
            items = by.get(impact, [])
            if not items:
                continue
            lines.append(f"[{impact}] {len(items)} rule(s):")
            for v in items[:max_items]:
                rule_id = v.get("id", "?")
                help_text = v.get("help", "")
                node_count = len(v.get("nodes", []))
                lines.append(f"  - {rule_id}: {help_text} (nodes={node_count})")
        return "\n".join(lines)


def run_axe(
    page: _PlaywrightPage,
    *,
    axe_js: str,
    tags: tuple[str, ...] = WCAG_AA_TAGS,
    include: str | None = None,
    exclude: tuple[str, ...] = (),
) -> AxeReport:
    """指定ページに axe-core を注入し、axe.run() の結果を返す。

    Args:
        page: 評価対象の Playwright Page。
        axe_js: axe.min.js の内容 (文字列)。fixture で 1 回だけ読み込み、
            複数テスト間で共有する。
        tags: 評価する WCAG ルールタグ。既定で WCAG 2.1 AA。
        include: 部分的に評価したい場合の CSS セレクタ (None = ドキュメント全体)。
        exclude: 検査対象から外す CSS セレクタ。

    Returns:
        AxeReport (violations / passes / incomplete / inapplicable)。

    Notes:
        - axe.run は Promise を返すため ``page.evaluate`` で await する。
        - context / options は ``axe.run(context, options)`` 形式に従う。
    """
    page.add_script_tag(content=axe_js)
    options = {
        "runOnly": {"type": "tag", "values": list(tags)},
        # 結果サイズを小さく保つ (CI ログ可読性)
        "resultTypes": ["violations", "incomplete"],
    }
    context: Any = "document"
    if include or exclude:
        context = {}
        if include:
            context["include"] = [[include]]
        if exclude:
            context["exclude"] = [[s] for s in exclude]
    js = (
        "async ({context, options}) => {"
        "  const r = await axe.run(context, options);"
        # T19 DR C-2: resultTypes=['violations','incomplete'] と整合させる。
        # passes / inapplicable は axe-core 仕様で常に空配列で返るため取得しない。
        "  return JSON.stringify({"
        "    violations: r.violations || [],"
        "    incomplete: r.incomplete || []"
        "  });"
        "}"
    )
    raw = page.evaluate(js, {"context": context, "options": options})
    data: dict[str, Any] = json.loads(raw)
    return AxeReport(
        violations=data.get("violations", []) or [],
        incomplete=data.get("incomplete", []) or [],
    )


def write_artifact(
    report: AxeReport,
    *,
    test_name: str,
    artifacts_dir: Path | None = None,
) -> Path | None:
    """違反内容を JSON ファイルに書き出す (T19 DR M-3)。

    Args:
        report: ``run_axe`` の結果。
        test_name: アーティファクトファイル名のベース (例: ``"test_login"``)。
        artifacts_dir: 出力先ディレクトリ。None なら ``tests/a11y/_artifacts``。

    Returns:
        書き出したパス。violations が空ならファイルを作らず ``None`` を返す。
    """
    if not report.violations and not report.incomplete:
        return None
    base_dir = artifacts_dir or Path(__file__).resolve().parent / "_artifacts"
    base_dir.mkdir(parents=True, exist_ok=True)
    out_path = base_dir / f"{test_name}_violations.json"
    payload = {
        "test_name": test_name,
        "violations": report.violations,
        "incomplete": report.incomplete,
        "by_impact": report.by_impact(),
        "blocking_count": report.blocking_count(),
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


def assert_no_blocking_violations(
    report: AxeReport,
    page_label: str,
    *,
    test_name: str | None = None,
) -> None:
    """Critical/Serious 違反 0 件を assert する共通 helper。

    Args:
        report: ``run_axe`` の結果。
        page_label: 失敗メッセージ用ラベル (例: ``"/login"``)。
        test_name: artifact 書き出し用ベース名 (None なら page_label から生成)。
    """
    if report.blocking_count() == 0:
        return
    # T19 DR M-3: 失敗時のみアーティファクトを書き出す
    safe_name = test_name or page_label.strip("/").replace("/", "_") or "page"
    try:
        write_artifact(report, test_name=safe_name)
    except OSError:
        # artifact 書き出し失敗は本テスト失敗の根本要因ではないため抑制
        pass
    raise AssertionError(f"axe-core blocking violations on {page_label}:\n{report.pretty()}")


__all__ = [
    "BLOCKING_IMPACTS",
    "WCAG_AA_TAGS",
    "AxeReport",
    "assert_no_blocking_violations",
    "axe_script_path",
    "run_axe",
    "write_artifact",
]
