"""ダミーデータ生成スクリプト (T03/T04 prep).

NFR-S-20 整合: 機能名はすべて架空のダミー語彙のみを使用 (本物の業務機能名は使わない).
NFR-Q-08/09 / NFR-O-05 用に PoC 段階で gold-set 検証可能な構造を生成する.

実行例:
    python scripts/generate_dummy_data.py \
        --root C:\\dummy_test --features 50 --files-per-feature 5 \
        --include-archived --include-variants --seed 20260514

依存: 標準ライブラリのみ.
"""

from __future__ import annotations

import argparse
import json
import random
import string
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable


# ---------------------------------------------------------------------------
# ダミー語彙 (NFR-S-20: 本物の機能名は一切含まない. すべて架空のローマ字 + 接尾辞)
# ---------------------------------------------------------------------------

DUMMY_FEATURE_STEMS: list[str] = [
    # 50 個用意 (a-z で始まる架空語彙). 「Akari/Botan/Catalog/Denwa...」のような
    # 業務に紐づかない記号的な語のみ.
    "Akari", "Botan", "Catalog", "Denwa", "Echo",
    "Fugu", "Ginga", "Hinata", "Iroha", "Junko",
    "Kasumi", "Lumen", "Mizore", "Nagi", "Orion",
    "Pochi", "Quanta", "Ringo", "Sora", "Tsubaki",
    "Umibe", "Velvet", "Wakaba", "Xenon", "Yuzu",
    "Zephyr", "Asagao", "Botaru", "Chouchou", "Daikon",
    "Ebizo", "Fukuro", "Geppou", "Hagi", "Ichigo",
    "Jakuren", "Kuzira", "Lila", "Momiji", "Negi",
    "Ohagi", "Pinkubara", "Quokka", "Rakkasei", "Sasayuri",
    "Tsukushi", "Ukon", "Vesta", "Wadachi", "Yamabuki",
]

# 接尾辞は機能設計書 §4.3 のシグナル語と整合 (機能/画面/API/処理/要件/バッチ/帳票).
DUMMY_FEATURE_SUFFIXES: list[str] = [
    "kinou",      # 機能
    "gamen",      # 画面
    "API",
    "shori",      # 処理
    "batch",
    "houkoku",    # 帳票
    "touroku",    # 登録 (機能名の一部として使用)
]

# プロジェクトラベル (target_root.label に相当, ダミー).
DUMMY_PROJECTS: list[str] = ["ProjectAlpha", "ProjectBeta"]

# カテゴリ別フォルダ (機能設計書 §4.3 のフォルダシグナルと整合).
CATEGORY_FOLDERS: dict[str, str] = {
    "requirements": "docs/requirements",
    "design":       "docs/design",
    "test":         "test",
    "implementation": "src",
    "other":        "notes",
}

# archived 用フォルダ.
ARCHIVED_FOLDER = "old_docs"

# variants 用接尾辞 (代表ファイル選定 §4.6 と整合).
VARIANT_SUFFIXES: list[str] = ["_v1", "_v2", "_saishin"]

# 周辺テキスト用ダミー語 (架空語のみで業務用語を排除).
DUMMY_BODY_WORDS: list[str] = [
    "riyousha", "touroku", "shinsei", "kakunin", "shouchou",
    "kanrisha", "ichiran", "shousai", "henkou", "sakujo",
    "hyouji", "kensaku", "fairu", "data", "houshiki",
    "param", "kekka", "syori", "shiken", "kankyou",
]


# ---------------------------------------------------------------------------
# データクラス
# ---------------------------------------------------------------------------

@dataclass
class FeatureSpec:
    """ダミー機能の生成仕様."""

    canonical: str                          # 例: "Akari kinou"
    aliases: list[str] = field(default_factory=list)
    project: str = "ProjectAlpha"
    cooccur_with: list[str] = field(default_factory=list)
    include_archived: bool = False
    include_variants: bool = False


@dataclass
class GeneratedFile:
    """生成済みファイルの記録 (manifest 出力用)."""

    path: str                # ルートからの相対パス
    canonical: str
    category: str            # requirements/design/test/implementation/other
    archived: bool
    variant: bool


# ---------------------------------------------------------------------------
# ヘルパ
# ---------------------------------------------------------------------------

def _safe_basename(token: str) -> str:
    """NTFS で利用可能な basename 構成要素に変換 (空白を _ へ).

    NTFS 予約文字 `<>:\"/\\|?*` は元から含まれないが念のためフィルタ.
    """

    bad = set('<>:"/\\|?*')
    cleaned = "".join(ch if ch not in bad else "_" for ch in token)
    return cleaned.replace(" ", "_")


def _make_aliases(canonical: str, rng: random.Random) -> list[str]:
    """canonical (例: ``Akari kinou``) から表記揺れ alias を生成.

    §4.3 alias 拡張仕様 (半角スペース有無 / ハイフン / 順序入替) に対応.
    """

    parts = canonical.split(" ")
    aliases: list[str] = []
    if len(parts) == 2:
        head, tail = parts
        aliases.append(f"{head}{tail}")              # スペースなし
        aliases.append(f"{head}-{tail}")             # ハイフン
        aliases.append(f"{tail} {head}")             # 順序入替
    # ローマ字大文字小文字バリアント (1 個だけ確率的に).
    if rng.random() < 0.5:
        aliases.append(canonical.lower())
    return aliases


def _body_text(canonical: str, rng: random.Random) -> str:
    """機能名 + 周辺ダミーテキスト 200〜500 文字を生成."""

    target_len = rng.randint(200, 500)
    chunks: list[str] = [f"# {canonical}", ""]
    chunks.append(f"## {canonical} no gaiyou")
    chunks.append(
        f"{canonical} dewa riyousha ga shinsei jouhou wo touroku suru. "
        f"kanren: {canonical} touroku gamen, {canonical} kakunin shori."
    )
    chunks.append("")
    chunks.append("## shousai")
    body = " ".join(rng.choice(DUMMY_BODY_WORDS) for _ in range(60))
    chunks.append(body)
    chunks.append("")
    chunks.append(f"## tag: dummy-feature, {canonical}")

    out = "\n".join(chunks)
    # 200 文字未満ならパディング.
    while len(out) < target_len:
        out += " " + rng.choice(DUMMY_BODY_WORDS)
    return out[: target_len + 50]    # 緩めの上限


# ---------------------------------------------------------------------------
# 機能仕様の生成
# ---------------------------------------------------------------------------

def build_feature_specs(
    feature_count: int,
    rng: random.Random,
    include_archived: bool,
    include_variants: bool,
) -> list[FeatureSpec]:
    """canonical + alias + 共起ペア込みの機能仕様一覧を返す."""

    if feature_count > len(DUMMY_FEATURE_STEMS):
        raise ValueError(
            f"feature_count={feature_count} は語彙数 {len(DUMMY_FEATURE_STEMS)} を超えています"
        )

    specs: list[FeatureSpec] = []
    for i in range(feature_count):
        stem = DUMMY_FEATURE_STEMS[i]
        suffix = DUMMY_FEATURE_SUFFIXES[i % len(DUMMY_FEATURE_SUFFIXES)]
        canonical = f"{stem} {suffix}"
        project = DUMMY_PROJECTS[i % len(DUMMY_PROJECTS)]
        spec = FeatureSpec(
            canonical=canonical,
            aliases=_make_aliases(canonical, rng),
            project=project,
            include_archived=include_archived and (i % 7 == 0),  # 約 1/7 が archived
            include_variants=include_variants and (i % 3 == 0),  # 約 1/3 に variants
        )
        specs.append(spec)

    # 共起ペアを 30% の機能に付与.
    for spec in specs:
        if rng.random() < 0.3:
            partners = rng.sample(
                [s.canonical for s in specs if s.canonical != spec.canonical],
                k=min(2, len(specs) - 1),
            )
            spec.cooccur_with = partners
    return specs


# ---------------------------------------------------------------------------
# ファイル生成
# ---------------------------------------------------------------------------

def _write_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _filename_for(
    canonical: str,
    category: str,
    variant_suffix: str = "",
    archived: bool = False,
    rng: random.Random | None = None,
) -> str:
    base = _safe_basename(canonical)
    label = {
        "requirements": "youken",
        "design": "sekkei",
        "test": "test",
        "implementation": "controller",
        "other": "memo",
    }[category]

    if archived:
        label = f"{label}_kyuu"

    if category == "implementation":
        # 実装ファイルは .py で生成.
        return f"{base}_{label}{variant_suffix}.py"
    if category == "test":
        return f"{base}_{label}{variant_suffix}.md"
    if category == "other":
        return f"{base}_{label}{variant_suffix}.txt"
    return f"{base}_{label}{variant_suffix}.md"


def _category_folder(project: str, category: str, archived: bool) -> str:
    if archived:
        return f"{project}/{ARCHIVED_FOLDER}"
    return f"{project}/{CATEGORY_FOLDERS[category]}"


def _generate_implementation_body(canonical: str, rng: random.Random) -> str:
    safe = _safe_basename(canonical)
    return (
        f'"""Dummy implementation for {canonical}."""\n\n'
        f"FEATURE_NAME = \"{canonical}\"\n\n"
        f"def {safe.lower()}_handler(req):\n"
        f"    # {canonical} no shori\n"
        f"    return {{\"feature\": FEATURE_NAME, \"status\": \"ok\"}}\n"
    )


def _generate_csv_body(canonical: str, rng: random.Random) -> str:
    rows = ["id,feature,note"]
    for i in range(5):
        rows.append(f"{i},{canonical},{rng.choice(DUMMY_BODY_WORDS)}")
    return "\n".join(rows)


def generate_files_for_feature(
    root: Path,
    spec: FeatureSpec,
    files_per_feature: int,
    rng: random.Random,
) -> list[GeneratedFile]:
    """1 機能あたり files_per_feature 件のダミーファイルを書き出す."""

    out: list[GeneratedFile] = []

    # まず 5 カテゴリの基本セット (requirements/design/test/impl/other).
    base_plan: list[tuple[str, bool, str]] = [
        ("requirements",   False, ""),
        ("design",         False, ""),
        ("test",           False, ""),
        ("implementation", False, ""),
        ("other",          False, ""),
    ]

    if spec.include_variants:
        # design カテゴリに variants を追加 (代表ファイル選定検証用).
        base_plan.append(("design", False, VARIANT_SUFFIXES[0]))   # _v1
        base_plan.append(("design", False, VARIANT_SUFFIXES[1]))   # _v2
        base_plan.append(("design", False, VARIANT_SUFFIXES[2]))   # _saishin

    if spec.include_archived:
        base_plan.append(("design", True, ""))                     # old_docs 配下

    # files_per_feature に合わせて先頭から採用.
    chosen = base_plan[:files_per_feature] if files_per_feature <= len(base_plan) else base_plan

    for category, archived, variant_suffix in chosen:
        rel_dir = _category_folder(spec.project, category, archived)
        filename = _filename_for(
            canonical=spec.canonical,
            category=category,
            variant_suffix=variant_suffix,
            archived=archived,
            rng=rng,
        )
        rel_path = f"{rel_dir}/{filename}"
        abs_path = root / rel_path

        # 中身を生成.
        if filename.endswith(".py"):
            content = _generate_implementation_body(spec.canonical, rng)
        elif filename.endswith(".csv"):
            content = _generate_csv_body(spec.canonical, rng)
        else:
            content = _body_text(spec.canonical, rng)
            # 共起機能を本文に紛れ込ませる (FR-29 影響範囲調査検証用).
            if spec.cooccur_with:
                content += "\n\n## related\n" + "\n".join(
                    f"- {co}" for co in spec.cooccur_with
                )
            # alias も自然に登場させる (NFR-Q-07 alias 検証用).
            if spec.aliases:
                alias = rng.choice(spec.aliases)
                content += f"\n\nalias: {alias}\n"

        _write_file(abs_path, content)
        out.append(GeneratedFile(
            path=rel_path.replace("\\", "/"),
            canonical=spec.canonical,
            category=category,
            archived=archived,
            variant=bool(variant_suffix),
        ))
    return out


# ---------------------------------------------------------------------------
# manifest 出力
# ---------------------------------------------------------------------------

def write_manifest(
    root: Path,
    specs: list[FeatureSpec],
    files: list[GeneratedFile],
) -> Path:
    """生成済みファイル一覧 + 機能仕様を JSON で書き出し."""

    manifest = {
        "version": 1,
        "dummy_only": True,
        "feature_count": len(specs),
        "file_count": len(files),
        "features": [
            {
                "canonical": s.canonical,
                "aliases": s.aliases,
                "project": s.project,
                "cooccur_with": s.cooccur_with,
                "include_archived": s.include_archived,
                "include_variants": s.include_variants,
            }
            for s in specs
        ],
        "files": [
            {
                "path": f.path,
                "canonical": f.canonical,
                "category": f.category,
                "archived": f.archived,
                "variant": f.variant,
            }
            for f in files
        ],
    }
    manifest_path = root / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return manifest_path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="ダミーデータ生成 (NFR-S-20 整合, 架空機能名のみ)",
    )
    parser.add_argument("--root", type=Path, required=True,
                        help="出力ルート (例: C:\\dummy_test)")
    parser.add_argument("--features", type=int, default=50,
                        help="生成する機能数 (デフォルト 50, 最大 %d)" % len(DUMMY_FEATURE_STEMS))
    parser.add_argument("--files-per-feature", type=int, default=5,
                        help="1 機能あたりのファイル数 (デフォルト 5)")
    parser.add_argument("--include-archived", action="store_true",
                        help="old_docs 配下に archived ファイルを生成")
    parser.add_argument("--include-variants", action="store_true",
                        help="_v1/_v2/_saishin の variants を生成")
    parser.add_argument("--seed", type=int, default=20260514,
                        help="乱数シード (再現性確保)")
    parser.add_argument("--locale", choices=["ja"], default="ja",
                        help="出力ロケール (現状 ja 固定)")
    parser.add_argument("--dry-run", action="store_true",
                        help="ファイル書き込みせず件数のみ表示")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    rng = random.Random(args.seed)

    if args.features <= 0 or args.files_per_feature <= 0:
        print("ERROR: --features と --files-per-feature は 1 以上", file=sys.stderr)
        return 2

    root: Path = args.root
    if root.exists() and any(root.iterdir()):
        # 既存ディレクトリが空でない場合は警告のみ. PoC 段階では上書き許容.
        print(f"WARN: {root} は既に存在し空ではありません. 上書きを実施します.",
              file=sys.stderr)

    specs = build_feature_specs(
        feature_count=args.features,
        rng=rng,
        include_archived=args.include_archived,
        include_variants=args.include_variants,
    )

    print(f"[dummy-gen] 機能仕様 {len(specs)} 件を構築 (seed={args.seed}, locale={args.locale})")

    if args.dry_run:
        # 各機能の生成予定ファイル数を推定 (基本 5 + variants 3 + archived 1).
        est_per_feature = min(
            args.files_per_feature,
            5 + (3 if args.include_variants else 0) + (1 if args.include_archived else 0),
        )
        total = sum(
            min(
                args.files_per_feature,
                5
                + (3 if spec.include_variants else 0)
                + (1 if spec.include_archived else 0),
            )
            for spec in specs
        )
        print(f"[dummy-gen] dry-run: 推定総ファイル数 ~{total} (avg {est_per_feature}/feature)")
        return 0

    all_files: list[GeneratedFile] = []
    for spec in specs:
        all_files.extend(
            generate_files_for_feature(
                root=root,
                spec=spec,
                files_per_feature=args.files_per_feature,
                rng=rng,
            )
        )

    manifest_path = write_manifest(root, specs, all_files)
    print(f"[dummy-gen] {len(all_files)} ファイルを {root} に生成 (manifest: {manifest_path})")
    print(f"[dummy-gen] プロジェクト: {sorted({s.project for s in specs})}")
    print(f"[dummy-gen] archived: {sum(1 for f in all_files if f.archived)} 件 / "
          f"variants: {sum(1 for f in all_files if f.variant)} 件")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
