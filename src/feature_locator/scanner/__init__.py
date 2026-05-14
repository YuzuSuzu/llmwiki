"""Scanner Worker: target_roots 巡回 + 差分検知 + 変換 + 事前計算。

ADR-011 Read-Only Source Policy: target_roots への書込厳禁。
ADR-016 staging コピー: Office ロック対策のためローカル一時にコピーしてから変換。
"""
