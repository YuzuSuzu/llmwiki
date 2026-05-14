"""スパイク共通フィクスチャ (プレースホルダ).

参照: doc/output/05_poc_spike_plan.md §2.5 ダミーデータ生成 / 付録 A.1 共通フィクスチャ

本 conftest は `tests/spikes/` 配下のスパイクテストでのみ使用される。
親 `tests/conftest.py` (別エージェントが作成予定) と衝突しないよう、
fixture スコープを spikes 専用に閉じる。

実機担当者の作業:
    1. `scripts/generate_dummy_data.py` を実装 (§2.5 のスキーマ準拠)
    2. `scripts/apply_dummy_acls.ps1` で NTFS ACL をバルク設定
    3. 環境変数 `SPIKE_TEST_SID` / `SPIKE_UNC_ROOT` を設定
    4. `state/spike_fixtures/` に固定データセットを配置
    5. 各 fixture の `NotImplementedError` を実装に差し替え
"""

from __future__ import annotations

import json
import os
import random
import time
from pathlib import Path
from typing import Callable

import pytest


# ---------------------------------------------------------------------------
# セッション固定: 乱数シード (NFR-M-12 整合 / §2.4 #6 再現性)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session", autouse=True)
def fix_seeds() -> None:
    """乱数シード固定. PYTHONHASHSEED は pytest 起動前に設定すること推奨."""
    random.seed(42)
    # numpy はオプション依存にする (未インストール環境でも skip 可能)
    try:
        import numpy as np  # type: ignore

        np.random.seed(42)
    except ImportError:
        pass
    os.environ.setdefault("PYTHONHASHSEED", "0")


# ---------------------------------------------------------------------------
# 結果出力ディレクトリ (§2.6 結果フォーマット)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def spike_results_dir() -> Path:
    """spike_results/ ディレクトリ. 環境変数 SPIKE_RESULTS_DIR で上書き可."""
    base = Path(os.environ.get("SPIKE_RESULTS_DIR", "spike_results"))
    base.mkdir(parents=True, exist_ok=True)
    return base


# ---------------------------------------------------------------------------
# verdict.json 書き出しヘルパ (§2.6 v0.3 スキーマ)
# ---------------------------------------------------------------------------
@pytest.fixture
def write_verdict(spike_results_dir: Path) -> Callable[..., None]:
    """verdict.json を書き出すヘルパ.

    §2.6 v0.3 スキーマ (plan_b 欄拡張) 準拠.
    """

    def _write(
        spike_id: str,
        verdict: str,
        metrics: dict,
        threshold: dict,
        rationale: str,
        plan_b_applicable: bool = False,
        plan_b_id: str | None = None,
        requires_requirement_change: bool = False,
        requires_arch_change: bool = False,
    ) -> None:
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        out_dir = spike_results_dir / spike_id / timestamp
        out_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "spike_id": spike_id,
            "verdict": verdict,
            "metrics": metrics,
            "threshold": threshold,
            "rationale": rationale,
            "plan_b_applicable": plan_b_applicable,
            "plan_b_id": plan_b_id,
            "requires_requirement_change": requires_requirement_change,
            "requires_arch_change": requires_arch_change,
            "operator": os.environ.get("SPIKE_OPERATOR", "unknown"),
            "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "re_execution_count": 0,
            "previous_verdict_id": None,
        }
        (out_dir / "verdict.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    return _write


# ---------------------------------------------------------------------------
# ダミーパス fixtures (NotImplementedError プレースホルダ)
# ---------------------------------------------------------------------------
@pytest.fixture
def dummy_paths_10k(tmp_path: Path) -> list[str]:
    """1 万ファイルのダミーパス.

    TODO(spike): scripts/generate_dummy_data.py から呼び出すか、
    本 fixture 内で `--files 10000 --users 1 --visibility-rate 0.5` 相当を生成する.
    各ファイルには `icacls` で 3 ACE を設定 (Domain Users:R, svc_featlocator:R, test SID:R).

    暫定実装: 空ファイル touch のみ (ACL は別途設定). 実機では
    scripts/apply_dummy_acls.ps1 で NTFS ACL バルク適用を行う.
    """
    raise NotImplementedError(
        "実機で scripts/generate_dummy_data.py + apply_dummy_acls.ps1 を整備後に有効化"
    )


@pytest.fixture
def dummy_paths_100k(tmp_path: Path) -> list[str]:
    """10 万ファイルのダミーパス (スパイク 02 大規模 / スパイク 08 容量試験).

    TODO(spike): 1 万版と同様、scripts/generate_dummy_data.py 経由で生成する.
    生成時間は 5〜10 分を見込む (NTFS ACL 適用込み).
    """
    raise NotImplementedError(
        "実機で 10 万ファイル + ACL 適用 (約 5〜10 分) を整備後に有効化"
    )


@pytest.fixture
def test_sid() -> str:
    """テスト SID (AD テスト OU の機械生成アカウント).

    環境変数 SPIKE_TEST_SID から取得. 未設定なら skip.
    例: S-1-5-21-1234567890-1234567890-1234567890-1001
    """
    sid = os.environ.get("SPIKE_TEST_SID")
    if not sid:
        pytest.skip("SPIKE_TEST_SID 未設定 (例: S-1-5-21-... 形式の AD テストユーザ SID)")
    return sid


@pytest.fixture
def dummy_unc_root() -> str:
    """ダミー UNC ルートのパス.

    環境変数 SPIKE_UNC_ROOT で上書き可. 既定はローカルテスト共有.
    実機では `\\fileserver\\share\\spike03` 形式.
    """
    return os.environ.get("SPIKE_UNC_ROOT", r"\\localhost\test_share")


@pytest.fixture
def dummy_unc_root_secondary() -> str:
    """2 つめの UNC ルート (スパイク 04 ネット断試験用).

    切断側ルート. 環境変数 SPIKE_UNC_ROOT_SECONDARY で指定.
    """
    root = os.environ.get("SPIKE_UNC_ROOT_SECONDARY")
    if not root:
        pytest.skip("SPIKE_UNC_ROOT_SECONDARY 未設定 (例: \\\\fs02\\share\\spike04)")
    return root


@pytest.fixture
def dummy_sids_100() -> list[str]:
    """100 ユーザ分のテスト SID 一覧.

    TODO(spike): AD テスト OU の `TestUser_001` 〜 `TestUser_100` の SID を
    PowerShell `Get-ADUser | Select SID` で抽出し dummy_sids.txt に保存,
    本 fixture で読み込む.
    """
    raise NotImplementedError(
        "AD テスト OU の SID 100 件を dummy_sids.txt に整備後に有効化"
    )


@pytest.fixture
def fts5_db_10k(tmp_path: Path):
    """1 万ファイル分の FTS5 index DB.

    TODO(spike): pysqlite3-binary (FTS5 オプション付) で本番スキーマ同一 DDL を投入.
    本番スキーマは FD §3 の `files` / `file_acls` / `feature_acls` / `audit_log` 等.
    """
    raise NotImplementedError(
        "FTS5 オプション付 sqlite3 で本番スキーマ準拠の files テーブル投入が必要"
    )


@pytest.fixture
def fts5_db_100k(tmp_path: Path):
    """10 万ファイル分の FTS5 index DB (スパイク 02 大規模シナリオ)."""
    raise NotImplementedError("10 万 FTS5 index 構築 (約 2 分) 整備後に有効化")


@pytest.fixture
def fake_clock():
    """NFR-M-12 整合の Clock Port (DR2 Critical 3).

    レイテンシ計測自体は perf_counter で OK だが,
    業務ロジック (audit_log の hash chain, TTL 判定) には FakeClock を注入する.
    """

    class FakeClock:
        def __init__(self, start: float = 0.0) -> None:
            self._now = start

        def now(self) -> float:
            return self._now

        def advance(self, dt: float) -> None:
            self._now += dt

    return FakeClock()


@pytest.fixture
def spike_base_url() -> str:
    """スパイク 04/05/06 用 API base URL.

    実機では別プロセスで FastAPI スケルトンを起動済み前提.
    環境変数 SPIKE_BASE_URL で上書き可.
    """
    return os.environ.get("SPIKE_BASE_URL", "http://localhost:8000")
