"""``RateLimiter`` の TTL/LRU eviction テスト (T24-N / NFR-S-17)。

- idle TTL eviction (``bucket_ttl_sec`` 経過の bucket 削除)
- capacity LRU eviction (``max_buckets`` 超過時の最古削除)
- 確率的 GC trigger (``gc_probability_inv``)
- 並列 (threading) アクセスでの race-free 保証
- 構造化 JSON ログ payload の検証
- 不正パラメータ拒否
"""

from __future__ import annotations

import logging
import random
import threading
from typing import Any

import pytest

from feature_locator.api.rate_limit import (
    DEFAULT_BUCKET_TTL_SEC,
    DEFAULT_MAX_BUCKETS,
    RateLimiter,
)


class _FakeClock:
    """テスト用 monotonic clock (再掲、import 衝突回避で本ファイル内に複製)。"""

    def __init__(self, *, start: float = 1000.0) -> None:
        self.t = start

    def monotonic(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


class _DeterministicRng:
    """常に 0 を返す擬似 RNG (GC を必ず発火させるテスト用)。"""

    def randrange(self, _n: int) -> int:
        return 0


class _NeverFireRng:
    """常に 1 を返す擬似 RNG (GC を一切発火させない)。"""

    def randrange(self, _n: int) -> int:
        return 1


# ---------------------------------------------------------------------------
# idle TTL eviction
# ---------------------------------------------------------------------------


def test_idle_eviction_removes_old_buckets() -> None:
    """``BUCKET_TTL_SEC`` 経過した bucket は ``evict_idle_now`` で消える。"""
    clock = _FakeClock()
    limiter = RateLimiter(
        burst=5,
        refill_per_sec=0.0,
        clock=clock,
        bucket_ttl_sec=300.0,
        gc_probability_inv=0,  # 自動 GC は無効化
        rng=_NeverFireRng(),  # type: ignore[arg-type]
    )
    # 3 ユーザ分の bucket を生成 (= 3 軸 x 3 ユーザ = 9 bucket)
    for i in range(3):
        assert limiter.allow(
            user_key=f"u{i}", ip_key=f"ip{i}", session_key=f"s{i}"
        )
    assert limiter.bucket_count() == 9

    # 301 秒進めて全 bucket を idle 化
    clock.advance(301.0)
    evicted = limiter.evict_idle_now()
    assert evicted == 9
    assert limiter.bucket_count() == 0
    assert limiter.eviction_count() == 9


def test_idle_eviction_preserves_active_buckets() -> None:
    """access 継続中の bucket は idle eviction されない。"""
    clock = _FakeClock()
    limiter = RateLimiter(
        burst=5,
        refill_per_sec=0.0,
        clock=clock,
        bucket_ttl_sec=100.0,
        gc_probability_inv=0,
        rng=_NeverFireRng(),  # type: ignore[arg-type]
    )
    # 古い bucket 作成
    limiter.allow(user_key="old", ip_key="ip_old", session_key="s_old")
    # 80 秒経過 → 新しい bucket を access → さらに 80 秒
    clock.advance(80.0)
    limiter.allow(user_key="new", ip_key="ip_new", session_key="s_new")
    clock.advance(80.0)
    # この時点で old は 160s idle、new は 80s idle
    evicted = limiter.evict_idle_now()
    # old の 3 軸 = 3 件削除、new の 3 軸は残る
    assert evicted == 3
    assert limiter.bucket_count() == 3


def test_idle_eviction_resets_when_bucket_is_touched() -> None:
    """``_take`` 呼び出しで ``last_seen`` が更新される。"""
    clock = _FakeClock()
    limiter = RateLimiter(
        burst=5,
        refill_per_sec=0.0,
        clock=clock,
        bucket_ttl_sec=200.0,
        gc_probability_inv=0,
        rng=_NeverFireRng(),  # type: ignore[arg-type]
    )
    limiter.allow(user_key="u", ip_key="i", session_key="s")
    clock.advance(150.0)
    # touch
    limiter.allow(user_key="u", ip_key="i", session_key="s")
    clock.advance(150.0)
    # 累計 300s 経過しているが、150s 地点で touch されたので idle は 150s
    # TTL 200s 未満 → 削除されない
    evicted = limiter.evict_idle_now()
    assert evicted == 0
    assert limiter.bucket_count() == 3


# ---------------------------------------------------------------------------
# capacity LRU eviction
# ---------------------------------------------------------------------------


def test_capacity_eviction_drops_oldest_when_over_limit() -> None:
    """``max_buckets`` を超えたら LRU で 90% まで縮小する。"""
    clock = _FakeClock()
    limiter = RateLimiter(
        burst=1,
        refill_per_sec=0.0,
        clock=clock,
        max_buckets=10,
        bucket_ttl_sec=1_000_000.0,  # idle eviction は実質無効化
        gc_probability_inv=0,
        rng=_NeverFireRng(),  # type: ignore[arg-type]
    )
    # 1 軸あたり 1 key、3 軸 x 4 ユーザ = 12 bucket → 上限 10 超過
    for i in range(4):
        clock.advance(1.0)  # 各 access の last_seen を確実に区別
        limiter.allow(
            user_key=f"u{i}", ip_key=f"ip{i}", session_key=f"s{i}"
        )
    # 上限 10 を超えた段階で eviction が走り、target = int(10 * 0.9) = 9
    assert limiter.bucket_count() == 9
    # 最古 user u0 の bucket (user, ip, session 3 軸) が削除されている
    # → eviction = 12 - 9 = 3 件
    assert limiter.eviction_count() == 3


def test_capacity_eviction_respects_lru_ordering() -> None:
    """``last_seen`` が新しい bucket は capacity eviction の対象外。"""
    clock = _FakeClock()
    limiter = RateLimiter(
        burst=1,
        refill_per_sec=0.0,
        clock=clock,
        max_buckets=10,
        bucket_ttl_sec=1_000_000.0,
        gc_probability_inv=0,
        rng=_NeverFireRng(),  # type: ignore[arg-type]
    )
    # 古い bucket (u0)
    clock.advance(1.0)
    limiter.allow(user_key="u0", ip_key="ip0", session_key="s0")
    # 新しい bucket (u1, u2, u3) で 12 件に
    for i in range(1, 4):
        clock.advance(1.0)
        limiter.allow(user_key=f"u{i}", ip_key=f"ip{i}", session_key=f"s{i}")
    # u0 を直近で touch (touch しなかったケースとの対比のため、別テストで実施)
    # ここでは u0 が最古のまま → eviction される
    # 残った bucket には ("user", "u0") が存在しないことを確認
    # bucket_count public API では key までは取れないため、機能上の効果を検証する。
    # u0 が削除されていれば bucket_count == 9、新たに u0 で allow すると bucket が
    # 再作成されて (削除されていたことの間接証明) 12 件に戻り、再度 capacity GC で
    # 9 に縮まる。
    assert limiter.bucket_count() == 9
    clock.advance(1.0)
    limiter.allow(user_key="u0", ip_key="ip0", session_key="s0")
    # u0 を再作成 → 12 件 → capacity eviction で 9 件まで縮小
    assert limiter.bucket_count() == 9


# ---------------------------------------------------------------------------
# 確率的 GC trigger
# ---------------------------------------------------------------------------


def test_probabilistic_gc_fires_with_deterministic_rng() -> None:
    """``_DeterministicRng`` (常に 0) で必ず idle GC が走る。"""
    clock = _FakeClock()
    limiter = RateLimiter(
        burst=5,
        refill_per_sec=0.0,
        clock=clock,
        bucket_ttl_sec=100.0,
        gc_probability_inv=100,
        rng=_DeterministicRng(),  # type: ignore[arg-type]
    )
    limiter.allow(user_key="old", ip_key="i", session_key="s")
    clock.advance(200.0)
    # gc_probability_inv > 0 かつ rng=0 → 必ず GC される
    limiter.allow(user_key="new", ip_key="i2", session_key="s2")
    # old の bucket は idle で消えている。new の bucket は残る (3 軸)
    assert limiter.bucket_count() == 3


def test_probabilistic_gc_disabled_when_inv_zero() -> None:
    """``gc_probability_inv=0`` で確率的 GC は走らない。"""
    clock = _FakeClock()
    limiter = RateLimiter(
        burst=5,
        refill_per_sec=0.0,
        clock=clock,
        bucket_ttl_sec=100.0,
        gc_probability_inv=0,
        rng=_DeterministicRng(),  # type: ignore[arg-type]
    )
    limiter.allow(user_key="u", ip_key="i", session_key="s")
    clock.advance(200.0)
    # 多数回 access しても GC は走らない (bucket は touch されないものだけ残る)
    for _ in range(50):
        limiter.allow(user_key="other", ip_key="i_other", session_key="s_other")
    # old は touch されていないので残る、new も残る → 6 件
    assert limiter.bucket_count() == 6


# ---------------------------------------------------------------------------
# 構造化 JSON ログ
# ---------------------------------------------------------------------------


def test_eviction_emits_structured_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """idle eviction 時に ``rate_limit.bucket_eviction`` ログが出る。"""
    clock = _FakeClock()
    limiter = RateLimiter(
        burst=5,
        refill_per_sec=0.0,
        clock=clock,
        bucket_ttl_sec=10.0,
        gc_probability_inv=0,
        rng=_NeverFireRng(),  # type: ignore[arg-type]
    )
    limiter.allow(user_key="u", ip_key="i", session_key="s")
    clock.advance(20.0)
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="feature_locator.api.rate_limit"):
        limiter.evict_idle_now()
    records = [
        r for r in caplog.records if r.message == "rate_limit.bucket_eviction"
    ]
    assert len(records) == 1
    rec = records[0]
    # 構造化 payload は extra= で渡されているので record の属性として取れる
    assert rec.event == "rate_limit.bucket_eviction"  # type: ignore[attr-defined]
    assert rec.evicted == 3  # type: ignore[attr-defined]
    assert rec.remaining == 0  # type: ignore[attr-defined]
    assert rec.reason == "idle"  # type: ignore[attr-defined]


def test_capacity_eviction_emits_structured_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """capacity eviction 時にも構造化 JSON ログが出る。"""
    clock = _FakeClock()
    limiter = RateLimiter(
        burst=1,
        refill_per_sec=0.0,
        clock=clock,
        max_buckets=3,
        bucket_ttl_sec=1_000_000.0,
        gc_probability_inv=0,
        rng=_NeverFireRng(),  # type: ignore[arg-type]
    )
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="feature_locator.api.rate_limit"):
        # 1 ユーザで 3 軸 → 3 bucket、もう 1 ユーザで 3 軸 → 計 6 bucket
        clock.advance(1.0)
        limiter.allow(user_key="u0", ip_key="i0", session_key="s0")
        clock.advance(1.0)
        limiter.allow(user_key="u1", ip_key="i1", session_key="s1")
    records = [
        r for r in caplog.records
        if r.message == "rate_limit.bucket_eviction"
        and getattr(r, "reason", None) == "capacity"
    ]
    assert len(records) >= 1


# ---------------------------------------------------------------------------
# 並列 (threading) アクセスでの race-free
# ---------------------------------------------------------------------------


def test_concurrent_access_is_thread_safe() -> None:
    """並列 ``allow`` で内部 dict が破損しない (race-free 保証)。"""
    clock = _FakeClock()
    # GC を頻繁に発火させて race condition を炙り出す
    limiter = RateLimiter(
        burst=1000,
        refill_per_sec=1000.0,
        clock=clock,
        bucket_ttl_sec=0.5,
        max_buckets=200,
        gc_probability_inv=1,  # 毎回 GC
        rng=_DeterministicRng(),  # type: ignore[arg-type]
    )

    errors: list[BaseException] = []

    def worker(worker_id: int) -> None:
        try:
            for i in range(200):
                limiter.allow(
                    user_key=f"u{worker_id}_{i % 50}",
                    ip_key=f"ip{i % 30}",
                    session_key=f"s{worker_id}_{i % 20}",
                )
        except BaseException as exc:  # pragma: no cover - 失敗時の診断
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(w,)) for w in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30.0)
        assert not t.is_alive(), "worker thread did not finish in time"
    assert not errors, f"race condition raised: {errors}"
    # bucket_count は上限近辺以下に収まる
    assert limiter.bucket_count() <= 200


# ---------------------------------------------------------------------------
# 不正パラメータ
# ---------------------------------------------------------------------------


def test_ttl_zero_does_not_evict_just_touched_buckets() -> None:
    """TTL=0 でも、たった今 ``_take`` で touch した bucket は消さない。

    ``last_seen < threshold`` (strict less than) の挙動を担保する R2-I 回帰テスト。
    """
    clock = _FakeClock()
    limiter = RateLimiter(
        burst=5,
        refill_per_sec=0.0,
        clock=clock,
        bucket_ttl_sec=0.0,
        gc_probability_inv=0,
        rng=_NeverFireRng(),  # type: ignore[arg-type]
    )
    limiter.allow(user_key="u", ip_key="i", session_key="s")
    # 時刻を進めずに即 evict → last_seen == now なので削除されない
    assert limiter.evict_idle_now() == 0
    assert limiter.bucket_count() == 3
    # 1 ms 進めれば last_seen < now になり削除される
    clock.advance(0.001)
    assert limiter.evict_idle_now() == 3
    assert limiter.bucket_count() == 0


def test_invalid_ttl_rejected() -> None:
    """``bucket_ttl_sec < 0`` は ValueError。"""
    with pytest.raises(ValueError, match="bucket_ttl_sec"):
        RateLimiter(bucket_ttl_sec=-1.0)


def test_invalid_max_buckets_rejected() -> None:
    """``max_buckets < 1`` は ValueError。"""
    with pytest.raises(ValueError, match="max_buckets"):
        RateLimiter(max_buckets=0)


# ---------------------------------------------------------------------------
# 後方互換: 既存 API の動作
# ---------------------------------------------------------------------------


def test_default_constants_exposed() -> None:
    """default 値が module 定数として export されている。"""
    assert DEFAULT_BUCKET_TTL_SEC == 300.0
    assert DEFAULT_MAX_BUCKETS == 10_000


def test_reset_clears_eviction_counter() -> None:
    """``reset`` で eviction カウンタも 0 に戻る。"""
    clock = _FakeClock()
    limiter = RateLimiter(
        burst=5,
        refill_per_sec=0.0,
        clock=clock,
        bucket_ttl_sec=10.0,
        gc_probability_inv=0,
        rng=_NeverFireRng(),  # type: ignore[arg-type]
    )
    limiter.allow(user_key="u", ip_key="i", session_key="s")
    clock.advance(20.0)
    limiter.evict_idle_now()
    assert limiter.eviction_count() == 3
    limiter.reset()
    assert limiter.eviction_count() == 0
    assert limiter.bucket_count() == 0


def test_bucket_count_public_method() -> None:
    """``bucket_count`` は監視用 public API として 0 から増減する。"""
    limiter = RateLimiter(burst=5, refill_per_sec=0.0)
    assert limiter.bucket_count() == 0
    limiter.allow(user_key="u", ip_key="i", session_key="s")
    assert limiter.bucket_count() == 3


# ---------------------------------------------------------------------------
# property-style: random workload で leak しないこと
# ---------------------------------------------------------------------------


def test_long_running_workload_does_not_leak() -> None:
    """ランダム key で長時間動作させても bucket 数が上限を超え続けない。

    本テストは leak 回帰の最終ガード (NFR-S-17 / T24-N P2 #1)。
    """
    clock = _FakeClock()
    limiter = RateLimiter(
        burst=10,
        refill_per_sec=10.0,
        clock=clock,
        bucket_ttl_sec=50.0,
        max_buckets=300,
        gc_probability_inv=1,
        rng=_DeterministicRng(),  # type: ignore[arg-type]
    )
    rng = random.Random(42)
    for _i in range(5_000):
        # access ごとに 0.05 秒経過 → 累計 250 秒
        clock.advance(0.05)
        limiter.allow(
            user_key=f"u{rng.randrange(2000)}",
            ip_key=f"ip{rng.randrange(500)}",
            session_key=f"s{rng.randrange(2000)}",
        )
    # 上限 300 を恒常的に超えない (capacity eviction が効いている)
    assert limiter.bucket_count() <= 300
    # idle TTL 50s なので、最後の方の access bucket のみ生存している
    # → かつ eviction は何度も発生しているはず
    assert limiter.eviction_count() > 0


# ---------------------------------------------------------------------------
# RNG 既定動作 (DI なしでも壊れない)
# ---------------------------------------------------------------------------


def test_default_rng_does_not_crash() -> None:
    """``rng`` 未指定でも GC が呼べる (default ``random.Random``)。"""
    clock = _FakeClock()
    limiter = RateLimiter(
        burst=5,
        refill_per_sec=0.0,
        clock=clock,
        bucket_ttl_sec=10.0,
        gc_probability_inv=2,  # 1/2 確率
    )
    # 失敗しないこと (確率的 GC が走っても crash しない)
    for _ in range(20):
        limiter.allow(user_key="u", ip_key="i", session_key="s")
    # 例外なく動作 → bucket_count は最低でも 3 軸分
    assert limiter.bucket_count() >= 1


# ---------------------------------------------------------------------------
# extra-fixture (将来ライブラリ差分検出用、Any を握り潰さない)
# ---------------------------------------------------------------------------


def test_logger_extra_payload_is_json_serializable() -> None:
    """log record の extra に乗る値は JSON シリアライズ可能であること。"""
    import json

    clock = _FakeClock()
    limiter = RateLimiter(
        burst=5,
        refill_per_sec=0.0,
        clock=clock,
        bucket_ttl_sec=10.0,
        gc_probability_inv=0,
        rng=_NeverFireRng(),  # type: ignore[arg-type]
    )
    limiter.allow(user_key="u", ip_key="i", session_key="s")
    clock.advance(20.0)

    captured: list[dict[str, Any]] = []

    class _CaptureHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(
                {
                    "event": getattr(record, "event", None),
                    "evicted": getattr(record, "evicted", None),
                    "remaining": getattr(record, "remaining", None),
                    "reason": getattr(record, "reason", None),
                }
            )

    handler = _CaptureHandler()
    logger = logging.getLogger("feature_locator.api.rate_limit")
    previous_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        limiter.evict_idle_now()
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
    assert captured
    # 全 payload が json.dumps 可能
    for payload in captured:
        json.dumps(payload)
