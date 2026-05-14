"""PoC スパイク計測テストスイート.

8 項目のスパイクを `pytest-benchmark` で実装するためのスケルトン。
詳細な計画は doc/output/05_poc_spike_plan.md (v0.3) を参照。

実行方法 (実機 Windows Server 2022 上):
    pytest tests/spikes/ -m spike --benchmark-json=spike_results/<id>/results.json

スパイク 8 項目:
    01: NTFS GetEffectiveRightsFromAcl スループット (NFR-P-04/05/11)
    02: FTS5 + Bitmap pre-filter p95 (NFR-P-01/09/11)
    03: UNC SMB スキャンスループット (NFR-P-08)
    04: ネットワーク断シミュレーション (NFR-R-07/08)
    05: L1 コールドスタート thundering herd 抑制 (NFR-P-01 冷時)
    06: audit_log 非同期キュー + バッチ書込 (NFR-O-06 / NFR-S-13)
    07: Wiki Renderer 全件再生成 (機能 1,000 件 ≤ 60 秒)
    08: L1 Bitmap 容量実測 (NFR-P-10 / アーキ §16)
"""
