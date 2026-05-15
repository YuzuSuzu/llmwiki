"""ベンチマーク用マジックナンバー定数 (T21 Round 1 DR M-3 対応)。

責務:
    - ハードコードされた閾値/ループ回数/容量上限を 1 箇所に集約
    - testing.md / python.md (SRP) 整合のため helpers.py から分離

参照:
    - doc/output/37_t21_dr_round1.md M-3
    - doc/output/39_t21_round1_fixes.md
"""

from __future__ import annotations

#: 計測タイムアウト (秒)。pytest.timeout で外乱を切る。
TIMEOUT_SEC: int = 30

#: 各 latency 計測ループのウォームアップ回数 (TTL 切替 / GC 慣らし)。
WARMUP_ROUNDS: int = 5

#: ベンチマーク latency サンプリングの最低件数 (M-3、p95 の信頼性確保)。
SAMPLE_SIZE: int = 100

#: NFR-P-04 eviction 検証用の SID 数。本番 1000 SID を縮退した代理値。
#: Round 2 DR M-8 で ``L1_MAX_SIDS`` を 100 → 500 に拡張したのに伴い、
#: eviction を確実に発生させるため 200 → 800 に引き上げた。
L1_TEST_SID_COUNT: int = 800

#: NFR-P-04 本番想定シナリオ用 SID 数 (eviction が常時発生する規模)。
PROD_TEST_SID_COUNT: int = 1_000

#: heavy プロファイル時に検討される本番想定ファイル数 (未実装の参考値)。
HEAVY_FILE_COUNT: int = 100_000

#: Bootstrap CI のリサンプル回数 (NFR-O-05 C-5 対応)。
BOOTSTRAP_SAMPLES: int = 1_000

#: Bootstrap CI の信頼水準 (95%)。
BOOTSTRAP_CI_ALPHA: float = 0.05

__all__ = [
    "BOOTSTRAP_CI_ALPHA",
    "BOOTSTRAP_SAMPLES",
    "HEAVY_FILE_COUNT",
    "L1_TEST_SID_COUNT",
    "PROD_TEST_SID_COUNT",
    "SAMPLE_SIZE",
    "TIMEOUT_SEC",
    "WARMUP_ROUNDS",
]
