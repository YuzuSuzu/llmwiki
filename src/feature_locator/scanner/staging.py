"""Office ファイル staging コピー (ADR-016)。

ADR-011 Read-Only Source Policy のもとで Office 系 (xlsx/docx/pptx/pdf) の
排他ロックを回避するため、target_roots からローカル ``state/staging/`` に
シャドウコピーを取り、解析処理はこのコピーに対して行う。

呼出契約:
1. ``copy_to_staging(src)`` で staging パスを取得。
2. 解析処理 (markitdown 変換、sha256 再計算 等) を staging パスで実行。
3. 処理完了後 ``cleanup(staging_path)`` または ``cleanup_all(run_id)`` で削除。

参照: 04_architecture.md v0.4 §8.1, ADR-016
"""

from __future__ import annotations

import logging
import shutil
import tempfile
import uuid
from pathlib import Path

logger = logging.getLogger(__name__)

#: ADR-016 対象拡張子 (ロック取得が頻発する Office / PDF)。
OFFICE_EXTENSIONS: frozenset[str] = frozenset(
    {".xlsx", ".xls", ".docx", ".doc", ".pptx", ".ppt", ".pdf"}
)


def needs_staging(source_path: str | Path) -> bool:
    """staging コピーが必要な拡張子か判定する。

    Args:
        source_path: 判定対象のパス。

    Returns:
        Office 系 (xlsx/docx/pptx/pdf 等) なら True。
    """
    ext = Path(source_path).suffix.lower()
    return ext in OFFICE_EXTENSIONS


class StagingArea:
    """staging コピーのライフサイクル管理。

    使用例:
        >>> staging = StagingArea(Path("state/staging"))
        >>> dst = staging.copy_to_staging(Path("//server/share/foo.xlsx"))
        >>> # ... 解析処理 ...
        >>> staging.cleanup(dst)

    1 回のスキャン実行で 1 インスタンスを共有し、最後に ``cleanup_all()``
    で run 全体の staging を削除する設計。
    """

    def __init__(self, root: str | Path, *, run_id: str | None = None) -> None:
        """初期化。

        Args:
            root: staging ディレクトリのベース (例: ``state/staging``)。
                  存在しなければ作成する。
            run_id: 任意の run 識別子。省略時は uuid4 で自動生成。
        """
        self._root = Path(root)
        self._root.mkdir(parents=True, exist_ok=True)
        self._run_id = run_id or uuid.uuid4().hex[:12]
        self._run_dir = self._root / self._run_id
        self._run_dir.mkdir(parents=True, exist_ok=True)
        self._copied: list[Path] = []

    @property
    def run_id(self) -> str:
        """この staging エリアの run 識別子。"""
        return self._run_id

    @property
    def run_dir(self) -> Path:
        """この run の staging ディレクトリ。"""
        return self._run_dir

    def copy_to_staging(self, source_path: str | Path) -> Path:
        """``source_path`` を staging にコピーして新しいパスを返す。

        Args:
            source_path: 原本パス (target_roots 配下、Read-Only)。

        Returns:
            staging コピー後のローカルパス。

        Raises:
            FileNotFoundError: 原本が存在しない。
            OSError: コピーに失敗 (空き容量不足等)。
        """
        src = Path(source_path)
        if not src.exists():
            raise FileNotFoundError(f"copy_to_staging: not found: {src}")
        if not src.is_file():
            raise OSError(f"copy_to_staging: not a regular file: {src}")

        # 衝突回避のため一意ディレクトリを作る (sha256 計算前なので短い uuid)
        unique = uuid.uuid4().hex[:8]
        sub = self._run_dir / unique
        sub.mkdir(parents=True, exist_ok=False)
        dst = sub / src.name

        # shutil.copy2 はメタデータも保持、ロック競合時は OSError
        # 読取オープンのみで原本を触らない (Read-Only Policy 準拠)
        shutil.copy2(src, dst)
        self._copied.append(dst)
        logger.debug(
            "copy_to_staging: copied",
            extra={"src": str(src), "dst": str(dst), "run_id": self._run_id},
        )
        return dst

    def cleanup(self, staging_path: str | Path) -> None:
        """1 件の staging コピーを削除する。

        Args:
            staging_path: ``copy_to_staging`` で取得したパス。
        """
        p = Path(staging_path)
        try:
            if p.exists():
                # 親 (unique uuid ディレクトリ) ごと削除
                parent = p.parent
                shutil.rmtree(parent, ignore_errors=True)
        except OSError as exc:
            logger.warning(
                "cleanup: failed", extra={"path": str(p), "error": str(exc)}
            )

    def cleanup_all(self) -> None:
        """この run の staging ディレクトリを丸ごと削除する。"""
        try:
            if self._run_dir.exists():
                shutil.rmtree(self._run_dir, ignore_errors=True)
        finally:
            self._copied.clear()

    def __enter__(self) -> StagingArea:
        """``with`` 構文サポート。"""
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        """``with`` を抜けるときに run 全体を片付ける。"""
        self.cleanup_all()


def make_default_staging(run_id: str | None = None) -> StagingArea:
    """既定の ``state/staging`` を使う ``StagingArea`` を生成する。

    Args:
        run_id: 任意の run 識別子。

    Returns:
        ``StagingArea`` インスタンス。

    Notes:
        テスト時は ``tempfile.gettempdir()`` を root に使うと CI で安全。
    """
    return StagingArea(Path("state/staging"), run_id=run_id)


def make_temp_staging(run_id: str | None = None) -> StagingArea:
    """tempfile ベースの ``StagingArea`` を生成する (テスト用)。"""
    return StagingArea(Path(tempfile.gettempdir()) / "feature_locator_staging", run_id=run_id)
