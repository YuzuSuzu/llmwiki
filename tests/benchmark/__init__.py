"""ベンチマーク基盤 (T21 Phase 9 NFR-O-05 再校正)。

本パッケージは ``pytest-benchmark`` を使った NFR 実機ロードテストを集約する。

対象 NFR (本番昇格判定):
    - NFR-P-01: 検索応答 p95 < 600ms
    - NFR-P-04: ACL キャッシュ命中率 > 95%
    - NFR-O-05: nDCG@20 ≥ 0.85 / F1 ≥ 0.85 / alias_recall ≥ 0.9
    - NFR-O-06: audit queue throughput > 100 events/sec

ロードプロファイル (環境変数 ``FL_LOAD_PROFILE``):
    - ``light`` (既定): 1 user x 100 req、開発用、~数秒
    - ``medium``: 10 user x 1k req、CI 用
    - ``heavy``: 100 user x 10k req、本番昇格判定用 (nightly)

参照:
    - doc/output/01_requirements.md v1.0 NFR-P / NFR-O 章
    - doc/output/29_audit_review_t20.md (T20 監査 Pass with conditions)
    - tests/spikes/spike_06_audit_async_queue.py (元 throughput PoC)
"""

from __future__ import annotations
