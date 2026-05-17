"""トークンバケット (Token Bucket) アルゴリズムによるレート制限実装。

T12 Phase 6 で導入し、T24-N で TTL eviction (期限切れバケット自動削除)
を追加した。

================================================================
このモジュールが何をするか (初心者向け概要)
================================================================
Web API には「同じユーザが短時間に大量にアクセス」してくる場合がある。
- 例1: ブラウザのリロード連打 (誤操作)
- 例2: 攻撃者が認証突破を試みる (brute force)
- 例3: バグでクライアントが無限ループしリクエストを送り続ける

このような状況ではサーバ資源 (CPU / DB 接続 / メモリ) が枯渇し、
正常な利用者にも影響が出る。それを防ぐのが「レート制限 (Rate Limit)」。

代表的なレート制限アルゴリズムには以下がある:
  1. 固定ウィンドウカウンタ      … シンプルだが境界付近で 2倍の burst を許容してしまう
  2. スライディングウィンドウ    … メモリ消費が大きい
  3. **トークンバケット**        … バーストを許容しつつ平均レートを守れる ← 本実装
  4. リーキーバケット            … トークンバケットと似ているが「定速で流す」モデル

トークンバケットの考え方 (バケツに水滴がポタポタ落ちるイメージ):
  - バケツの容量 (burst): 最大何個のトークンを溜められるか
  - 補充レート (refill_per_sec): 1 秒あたり何個のトークンが追加されるか
  - リクエスト 1 件で 1 トークン消費。バケツが空ならリクエスト拒否 (HTTP 429)。

このモジュールでは更に **3 軸 AND** という強化を行う:
  - 軸1 (user): 同じユーザによる集中アクセスを抑える
  - 軸2 (ip):   同一 IP からの異常トラフィックを抑える (NAT 配下に複数ユーザがいても OK)
  - 軸3 (session): セッション 1 本あたりの暴走を抑える
  全ての軸で許容されている場合のみ「許可」。1 つでも枯渇していたら拒否。

================================================================
設計判断
================================================================
- PoC では in-memory (dict) 実装。プロセス再起動で消える/単プロセス限定。
- 本番マルチプロセス・マルチサーバ展開では Redis 等の共有ストアに置換する (T22)。
- 時計は ``Clock`` ポート経由で注入可能 → テストで時間進行を完全制御できる。

================================================================
T24-N で追加した TTL / LRU eviction (メモリリーク対策)
================================================================
初期実装には「使い終わったバケットが永遠に dict に残り続ける」問題があった。
ユーザ数 × IP × セッションの組合せがどんどん増え、メモリを食い潰す。

対策として 2 段階の eviction (削除) を入れた:

  1. **TTL idle eviction**:
     ``BUCKET_TTL_SEC`` (既定 300 秒) より長くアクセスのない bucket を削除。
     ``_take()`` 呼び出し時に ``GC_PROBABILITY`` (既定 1/100) の確率で全走査。
     確率的に走らせる理由: 毎回走らせると O(N) のコストが毎回乗るが、確率的
     なら "amortized" (償却) で 1 リクエストあたり O(1) に近い。

  2. **Capacity LRU eviction**:
     上記 TTL 削除を経てもなお bucket 件数が ``MAX_BUCKETS`` (既定 10,000)
     を超えていたら、``last_seen`` が古い順 (= 最近使われていない順 = LRU) に
     ``MAX_BUCKETS * 0.9`` 件まで強制削減。これは上限ガード。

別スレッド/Timer は使わず、リクエスト処理スレッド内で完結させる:
- 理由1: テストで時間進行が決定論的になる
- 理由2: GC 専用スレッドの追加コスト/障害点を増やしたくない
- 理由3: ``_lock`` 内で実行されるので並列 ``allow`` と race-free

================================================================
参照
================================================================
- doc/output/01_requirements.md v1.0 NFR-S-17 (レート制限要件)
- doc/output/55_t24h_source_audit_report.md P2 #1 (メモリリーク監査)
- doc/output/57_t24n_rate_limit_ttl.md (T24-N 設計レポート)
"""

# `from __future__ import annotations` を書くと、型ヒントが遅延評価され
# (実行時には文字列扱い) になる。これにより前方参照や未 import 型を
# 型ヒントに書けて、循環 import を避けやすくなる (PEP 563)。
from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass

from feature_locator.api.constants import (
    RATE_LIMIT_DEFAULT_BURST,
    RATE_LIMIT_DEFAULT_REFILL_PER_SEC,
)

# モジュール固有 logger。logger 名は ``feature_locator.api.rate_limit``
# になり、構造化ログのフィルタ/集計の単位になる。
logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# モジュール定数 (チューニングパラメータの既定値)
# ------------------------------------------------------------------
# Python では「定数」は言語仕様としては存在しないので、慣習で
#   - 全大文字 (UPPER_SNAKE_CASE) にする
#   - 先頭アンダースコア (_FOO) で「モジュール内部限定」を示す
# という命名で区別する。

#: バケット idle TTL (秒)。これより長くアクセスのない bucket は GC で削除される。
#: 既定 300 秒 (= 5 分)。NFR-S-17 でカバーしたい "1 分以内の burst" の
#: 十分外側に置くことで「短期 burst 中に誤 GC される」リスクを避ける。
DEFAULT_BUCKET_TTL_SEC: float = 300.0

#: bucket 件数上限。超過時は LRU で MAX_BUCKETS * RETAIN_RATIO まで削減する。
#: 既定 10,000 件 ≒ 1 件あたり ~200B として ~2MB 程度のメモリ上限に相当。
DEFAULT_MAX_BUCKETS: int = 10_000

#: capacity eviction 後に残す比率 (削減目標)。
#: 例: 10,000 を超えたら 9,000 まで削減 → すぐにまた上限に達して再削減
#: …という pingpong を避けるため、上限の 90% まで一気に落とす。
#: 値を 1.0 に近づけると eviction loop が頻発するので、十分小さく取る。
_CAPACITY_RETAIN_RATIO: float = 0.9

#: 確率的 GC trigger 分母。``_take`` 呼び出し 1 回あたり
#: ``1 / DEFAULT_GC_PROBABILITY_INV`` (= 1/100 = 1%) の確率で全走査 GC を行う。
#: 大きくする → GC コストは下がるが idle bucket が残りやすい
#: 小さくする → GC が頻発し若干コスト増 (ただしまだ amortized で軽い)
DEFAULT_GC_PROBABILITY_INV: int = 100


# ``@dataclass`` デコレータを付けると、Python が __init__ / __repr__ /
# __eq__ などを自動生成してくれる (PEP 557)。
# 「単純なレコード型」を書くときに便利。手書きなら 10 行以上必要なコードを
# 数行に圧縮できる。
@dataclass
class _Bucket:
    """単一軸 (user / ip / session のいずれか) のトークンバケット内部表現。

    クラス名先頭の ``_`` はモジュール内部限定の意味 (公開 API ではない)。

    Attributes:
        tokens: 現在保持しているトークン数 (float)。
            float にしているのは ``refill_per_sec`` が小数になり得るため
            (例: 1 秒あたり 0.5 トークン補充 → 2 秒に 1 リクエスト許可)。
            ``< 1.0`` のとき消費不可。
        last_refill: 最後に ``tokens`` を更新した時刻 (monotonic 秒)。
            次回呼び出し時、この値からの経過時間 × refill_per_sec を
            足し込むことで「現在のトークン残量」を遅延計算する。
            時計は ``time.monotonic()`` 系を使う (壁時計と違い逆行しない)。
        last_seen: 最後にこの bucket がアクセスされた時刻 (monotonic 秒)。
            T24-N で追加。TTL eviction と LRU eviction の両方で使われる。
            TTL: ``last_seen < now - TTL`` なら削除
            LRU: ``last_seen`` の昇順で先頭から削除
    """

    tokens: float
    last_refill: float
    last_seen: float


class RateLimiter:
    """3 軸 (user / ip / session) AND トークンバケット + 自動メモリ管理。

    NFR-S-17 のレート制限要件を満たす本体クラス。
    Web API の middleware から呼ばれることを想定。

    ==================================================
    使い方 (代表例)
    ==================================================
    >>> limiter = RateLimiter(burst=20, refill_per_sec=5.0)
    >>> if limiter.allow(user_key="u123", ip_key="10.0.0.1", session_key="s99"):
    ...     # 処理を実行 (例: API ハンドラ本体)
    ...     pass
    ... else:
    ...     # HTTP 429 Too Many Requests を返す
    ...     pass

    ==================================================
    Memory 管理 (T24-N)
    ==================================================
    ``_take`` 呼び出しごとに対応する bucket の ``last_seen`` を更新し、
    ``_maybe_gc`` が確率的に idle bucket を削除する。さらに bucket 件数が
    ``max_buckets`` を超えたら LRU で強制縮小する。

    これにより、攻撃や誤動作で大量の bucket が生成されても、自動で清掃され
    プロセスのメモリが青天井に増えることはない。

    ==================================================
    Thread safety
    ==================================================
    全ての変更操作 (allow / reset / *_eviction) は ``self._lock``
    (``threading.Lock``) 保護下で行う。同じ ``_lock`` 内で GC も実行する
    ため、複数スレッドから並列に ``allow`` が呼ばれても dict の競合更新は
    発生しない (= race-free)。

    ==================================================
    決定論性 (テスト容易性)
    ==================================================
    - 時計: ``clock`` 引数で ``time.monotonic`` を差し替え可能。
    - 確率: ``rng`` 引数で ``random.Random`` を差し替え可能 (seed 固定可)。
    これにより「TTL を 1 秒に設定して 2 秒経過させた状態の GC を検証する」
    などの単体テストが可能。
    """

    def __init__(
        self,
        *,
        burst: int = RATE_LIMIT_DEFAULT_BURST,
        refill_per_sec: float = RATE_LIMIT_DEFAULT_REFILL_PER_SEC,
        clock: object | None = None,
        bucket_ttl_sec: float = DEFAULT_BUCKET_TTL_SEC,
        max_buckets: int = DEFAULT_MAX_BUCKETS,
        gc_probability_inv: int = DEFAULT_GC_PROBABILITY_INV,
        rng: random.Random | None = None,
    ) -> None:
        """RateLimiter を初期化する。

        Python の関数定義で ``*`` だけの引数 (``*,``) を書くと、それ以降の
        引数は「キーワード専用 (keyword-only)」になる。つまり呼び出し側は
        必ず ``burst=20`` のように名前で渡す必要があり、引数の順番を覚える
        必要が無く、可読性と安全性が上がる (PEP 3102)。

        Args:
            burst: バケット容量 (一気に許容する req 数)。
                大きくすると瞬間的な burst を許容しやすくなる。
                小さくすると burst 即拒否で「普通の利用」が壊れやすい。
                例: ``burst=20`` なら 0.1 秒以内に 20 req までは即許可。
            refill_per_sec: 1 秒あたりに補充するトークン数 (float)。
                平均レート上限を決める。例: ``5.0`` なら長期的に 5 req/sec まで。
                値が小数の場合、トークンが ``< 1`` の間は拒否、`>= 1` に
                なれば 1 req 許可、という挙動になる。
            clock: ``monotonic`` 属性を持つテスト用 clock (任意)。
                ``None`` なら標準 ``time.monotonic()`` を使う。
                monotonic を選ぶ理由は「壁時計と違って逆行しない」ため。
                NTP 同期等で時計が戻ると、レート制限が誤判定する可能性がある。
            bucket_ttl_sec: idle bucket の TTL (秒)。
                0 を指定すると「現在時刻より過去の bucket は全て削除」相当に
                なるが、``_take`` で touch した直後のもの (last_seen == now)
                は削除されない (strict less than 比較)。
            max_buckets: bucket 数の上限。
                超過時は LRU で ``max_buckets * 0.9`` まで強制縮小。
                1 未満は ``ValueError``。
            gc_probability_inv: 確率的 GC の分母。
                ``_take`` 1 回ごとに ``1/N`` 確率で idle eviction を発火。
                0 以下を指定すると確率的 GC は無効化される (テスト用)。
                ただし capacity eviction (LRU) は引き続き働く。
            rng: 確率判定用 RNG (``random.Random`` インスタンス)。
                テストで ``random.Random(seed=42)`` を渡せば
                「N 回目の ``_take`` で必ず GC される」状態を再現できる。
                None なら新規 ``random.Random()`` を内部生成。

        Raises:
            ValueError: ``bucket_ttl_sec`` が負、または ``max_buckets`` が 1 未満。
        """
        # ------- 入力値バリデーション (ガード節で早期 raise) -------
        # 不正値で動かし続けると後段で奇妙な挙動になるため、構築時点で弾く。
        # メッセージには「現在の値」を含めるとデバッグが楽になる。
        if bucket_ttl_sec < 0:
            raise ValueError(f"bucket_ttl_sec must be >= 0, got {bucket_ttl_sec}")
        if max_buckets < 1:
            raise ValueError(f"max_buckets must be >= 1, got {max_buckets}")

        # ------- 設定値を float / int に確定して保存 -------
        # 引数の型が int で来ても float で計算したい (refill との掛け算で
        # 小数を扱うため) ので、明示的に float() に通す。
        self._burst = float(burst)
        self._refill = float(refill_per_sec)

        # 注入された clock。``None`` なら ``self._now()`` で
        # ``time.monotonic()`` にフォールバック。
        self._clock = clock

        # threading.Lock は「同時に 1 スレッドだけが with 内に入れる」
        # mutex。``with self._lock:`` で取得し、ブロックを抜けると
        # 自動 release される (例外が起きても release される)。
        self._lock = threading.Lock()

        # bucket 本体。キーは (軸名, 識別子) のタプル。例:
        #   ("user", "u123"), ("ip", "10.0.0.1"), ("session", "abc...")
        # 軸ごとに dict を分けるより、1 つの dict に軸名込みで入れる方が
        # GC や iteration がシンプル。
        self._buckets: dict[tuple[str, str], _Bucket] = {}

        # T24-N: GC 設定
        self._bucket_ttl_sec = float(bucket_ttl_sec)
        self._max_buckets = int(max_buckets)
        self._gc_probability_inv = int(gc_probability_inv)

        # 確率判定用 RNG。
        # 注意: ruff S311 (suspicious-non-cryptographic-random-usage) を
        # ここでは無視する (noqa)。GC trigger は確率的負荷分散のためで、
        # 暗号用途ではない。暗号用途には ``secrets`` モジュールを使うこと。
        self._rng = rng if rng is not None else random.Random()  # noqa: S311

        # 累積 eviction 件数 (監視/テスト用メトリクス)。
        # int は immutable なので「再代入で更新」する。
        self._eviction_count_total: int = 0

    # ------------------------------------------------------------------
    # public API (既存互換 / 外部から呼び出して使う)
    # ------------------------------------------------------------------

    def allow(
        self,
        *,
        user_key: str,
        ip_key: str,
        session_key: str,
    ) -> bool:
        """3 軸 AND で「許可するか」を判定し、許可ならトークンを消費する。

        ==================================================
        アルゴリズム (重要)
        ==================================================
        - 全 3 軸からトークンを順番に 1 つずつ取得 (= 消費) する。
        - 途中で取得できない軸があった場合、それまでに取った軸のトークンを
          「巻き戻し (rollback)」する。これにより「拒否なのに片方の軸では
          トークンを 1 消費している」という不公平を防ぐ。
        - 全軸成功で初めて True を返す。

        Args:
            user_key: ユーザ識別子。
                未認証アクセスは ``"anon"`` 等で固定する (個別ユーザを
                識別できないので「anon バケット」として一括レート制限)。
            ip_key: クライアント IP アドレス文字列。
                プロキシ越しの場合、信頼できるヘッダ (X-Forwarded-For 等)
                から取り出す前提 (本クラスはパース責任を持たない)。
            session_key: セッション ID。
                Cookie が無い場合は ``"none"`` 等で固定する。

        Returns:
            True  … 3 軸全てで許可 → 呼び出し側は処理を続行
            False … 1 軸以上で拒否 → 呼び出し側は HTTP 429 を返す

        Note:
            戻り値が True のときだけ各軸から「実際に」トークンを 1 ずつ
            消費している。False の場合は内部で巻き戻し済なので、呼び出し側
            が後処理を考える必要はない。
        """
        # 現在時刻 (monotonic 秒) を 1 回だけ取得し、全軸で共通利用する。
        # 軸ごとに ``time.monotonic()`` を呼ぶと数 μs ずれる可能性があり、
        # その差で挙動がぶれるのを避ける。
        now = self._now()

        # ``with self._lock`` で mutex 取得。__enter__/__exit__ により例外
        # 時も確実に release される (Python の文脈管理プロトコル)。
        with self._lock:
            # AND セマンティクス: 全軸 OK でないと許可しない。
            # ピーク (= 「消費せずに見るだけ」) する仕組みは無いので、
            # 「3 つを連続消費 → どれか失敗したら既消費分を 1 戻す」
            # という rollback 方式で擬似的に atomic な all-or-nothing を実現。
            consumed: list[tuple[str, str]] = []  # 既に消費した軸のキー
            for axis, key in (
                ("user", user_key),
                ("ip", ip_key),
                ("session", session_key),
            ):
                if self._take(axis, key, now=now):
                    # 成功: 履歴に追加し次の軸へ
                    consumed.append((axis, key))
                else:
                    # 失敗: 既消費分を 1 ずつ戻す (上限 burst で clamp)
                    for caxis, ckey in consumed:
                        b = self._buckets.get((caxis, ckey))
                        if b is not None:
                            # min で clamp する理由:
                            # rollback で巻き戻した結果、bucket 容量を
                            # 超えた値になることはあり得ないが、念のため
                            # 防御コードとして clamp する (Defensive Programming)。
                            b.tokens = min(self._burst, b.tokens + 1.0)
                    # 拒否時も GC のチャンスを与える (確率判定なので頻度は低い)
                    self._maybe_gc(now)
                    return False
            # 全軸成功
            self._maybe_gc(now)
            return True

    def reset(self) -> None:
        """全バケットと累積メトリクスをクリアする (主にテスト用)。

        本番では通常呼ばない (運用中に呼ぶとレート制限の状態が一瞬抜ける)。
        テストでテストケース間の独立性を確保する用途を想定。
        """
        with self._lock:
            self._buckets.clear()
            self._eviction_count_total = 0

    # ------------------------------------------------------------------
    # public 監視 API (T24-N で追加)
    # ------------------------------------------------------------------

    def bucket_count(self) -> int:
        """現在保持中の bucket 件数を返す。

        Returns:
            現在の bucket dict のサイズ (int)。
            運用監視ダッシュボードや /metrics エンドポイントで参照する。

        Note:
            ``_lock`` を取って読むのは「他スレッドが GC 中に len() が
            一貫しない値を返す可能性」を排除するため。
        """
        with self._lock:
            return len(self._buckets)

    def eviction_count(self) -> int:
        """累積 eviction (削除) 件数を返す。

        Returns:
            プロセス起動 (または ``reset()``) からの累積削除件数。
            メモリ管理が想定通り動いているかの監視指標 (NFR-S-17)。
        """
        with self._lock:
            return self._eviction_count_total

    def evict_idle_now(self) -> int:
        """idle eviction を即時 (確率を介さず) 実行する。

        Returns:
            このコールで削除した bucket 数。

        Use cases:
            - 運用: メモリが急増した時の手動清掃。
            - テスト: 確率的 GC を待たず決定論的に GC を発火させる。
        """
        now = self._now()
        with self._lock:
            return self._evict_idle_locked(now)

    # ------------------------------------------------------------------
    # internal helpers (クラス内部から呼ぶ。下線始まりは「私的」の慣習)
    # ------------------------------------------------------------------

    def _now(self) -> float:
        """現在時刻 (monotonic 秒) を返す。

        Returns:
            monotonic 秒 (絶対値には意味なく、差分のみが意味を持つ)。

        Note:
            ``self._clock`` が注入されていればそれを優先。
            ``hasattr`` で ``monotonic`` 属性の有無を確認するのは、duck typing
            で「monotonic っぽいもの」なら何でも受け入れるため。
        """
        if self._clock is not None and hasattr(self._clock, "monotonic"):
            return float(self._clock.monotonic())
        return time.monotonic()

    def _take(self, axis: str, key: str, *, now: float) -> bool:
        """1 軸からトークンを 1 取得する。成功で True、失敗 (枯渇) で False。

        ==================================================
        計算式 (lazy refill)
        ==================================================
        毎秒タイマーで全 bucket を巡回するのは O(N) で重い。代わりに「呼ばれた
        時にだけ過去経過時間ぶんを足し込む」遅延補充方式を採用する。

            elapsed = now - bucket.last_refill
            bucket.tokens = min(burst, bucket.tokens + elapsed * refill_per_sec)
            bucket.last_refill = now

        ``min(burst, ...)`` で容量上限を超えないよう clamp する。これが無いと
        「何時間もアクセスしなかったユーザが無限トークンで一気に攻撃」を
        許してしまう。

        Args:
            axis: 軸名 (``"user"`` / ``"ip"`` / ``"session"`` のいずれか)。
                key 衝突を避けるため bucket 辞書のキーに含める。
            key: 軸内の識別子 (ユーザ ID / IP 文字列 / セッション ID)。
            now: 現在時刻 (monotonic 秒)。``allow()`` で取得した値を流用。

        Returns:
            True  … トークン取得成功 (1 消費済)
            False … トークン枯渇 (消費なし)

        Note:
            ``last_seen`` を毎回更新するため、生き続けている bucket は
            idle eviction の対象にならない。LRU eviction の対象には
            なる可能性があるが、対象になるのは「相対的に最も古い」もの
            だけなので、活発に使われている bucket は安全。
        """
        # (axis, key) のタプルを bucket 辞書のキーとして使う。
        # 軸ごとに辞書を分けず 1 つに集約することで GC / iteration が単純化。
        full_key = (axis, key)
        bucket = self._buckets.get(full_key)

        # 初回アクセス: bucket を新規作成。
        # 初期 tokens は ``burst`` 満杯から開始するため、新規ユーザでも
        # すぐに burst リクエストを送れる (一見「ザル」だが、burst を超えると
        # refill_per_sec のみで賄うことになるので長期的にはレート制限が効く)。
        if bucket is None:
            bucket = _Bucket(tokens=self._burst, last_refill=now, last_seen=now)
            self._buckets[full_key] = bucket
        else:
            # 既存 bucket: 「最後に見た時刻」を更新 (T24-N: TTL/LRU 判定の元)
            bucket.last_seen = now

        # 経過時間ぶんトークン補充。max(0, ...) は clock skew で
        # ``now < last_refill`` になるケース (時計逆行) の防御。
        elapsed = max(0.0, now - bucket.last_refill)
        bucket.tokens = min(self._burst, bucket.tokens + elapsed * self._refill)
        bucket.last_refill = now

        # 消費判定: 1.0 未満 (例: 0.7 トークン) では消費できない。
        # `< 1.0` を採用しているのは「整数 1 トークン = 1 リクエスト」を
        # 厳格に守るため。`< 1` でも動くが意図を明示するため float リテラル。
        if bucket.tokens < 1.0:
            return False
        bucket.tokens -= 1.0
        return True

    def _maybe_gc(self, now: float) -> None:
        """必要に応じて idle eviction → capacity eviction の順で GC 発火。

        本メソッドは ``self._lock`` 保持中に呼ばれることを想定する
        (= ``allow`` の中から呼ばれる)。

        Args:
            now: 現在時刻 (monotonic 秒)。

        ==================================================
        順序の選択理由
        ==================================================
        先に idle eviction を試すことで、まず非アクティブ bucket を削除し、
        それで bucket 数が ``max_buckets`` 以下に収まれば O(N log N) の
        capacity eviction (sort 必要) を回避できる。両方走るのは「短期間
        に多数の bucket を生成して埋め尽くす」最悪ケースのみ。
        """
        # idle eviction (確率的 trigger; 低コストの線形スキャン O(N))
        if self._gc_probability_inv > 0:
            # ``randrange(N)`` は [0, N) の乱数。== 0 で 1/N 確率。
            # ``random`` モジュールは Mersenne Twister 実装で高速。
            if self._rng.randrange(self._gc_probability_inv) == 0:
                self._evict_idle_locked(now)

        # capacity eviction (上限ガード; 強制実行)
        # idle 後でもなお超過していたら走らせる。
        if len(self._buckets) > self._max_buckets:
            self._evict_capacity_locked(now)

    def _evict_idle_locked(self, now: float) -> int:
        """idle (=長時間アクセスのない) bucket を削除する。

        本メソッドは ``self._lock`` 保持中に呼ぶこと (メソッド名末尾
        ``_locked`` は「ロック保持を前提とする」慣習)。

        Args:
            now: 現在時刻 (monotonic 秒)。

        Returns:
            削除した bucket 件数。

        ==================================================
        実装上の注意点
        ==================================================
        Python の dict はイテレート中に変更すると ``RuntimeError`` になる
        (= ``"dictionary changed size during iteration"``)。そのため、一旦
        削除対象キーをリストに集めてから別ループで削除する。

        判定は ``last_seen < threshold`` (strict less than)。``<=`` ではない
        理由は、TTL=0 や、たった今 ``_take`` で touch した bucket
        (``last_seen == now``) を誤削除しないため。
        """
        ttl = self._bucket_ttl_sec
        threshold = now - ttl

        # リスト内包表記で削除対象キーを収集 (1-pass)。
        # ``for k, b in self._buckets.items()`` は (key, value) を反復。
        stale_keys = [
            k for k, b in self._buckets.items() if b.last_seen < threshold
        ]
        # 削除フェーズ。dict[k] の削除は O(1) 平均。
        for k in stale_keys:
            del self._buckets[k]

        evicted = len(stale_keys)
        if evicted > 0:
            # 累積カウンタを増やし、構造化ログを 1 行出す。
            self._eviction_count_total += evicted
            logger.info(
                "rate_limit.bucket_eviction",
                # ``extra`` は logging で追加フィールドを渡す標準の口。
                # 構造化ログ (JSON) ハンドラがこの dict を取り出して
                # キー単位で出力する → ダッシュボードで集計しやすい。
                extra={
                    "event": "rate_limit.bucket_eviction",
                    "evicted": evicted,
                    "remaining": len(self._buckets),
                    "reason": "idle",
                    "ttl_sec": ttl,
                },
            )
        return evicted

    def _evict_capacity_locked(self, now: float) -> int:
        """LRU で bucket 数を ``max_buckets * RETAIN_RATIO`` まで縮小する。

        本メソッドは ``self._lock`` 保持中に呼ぶこと。

        Args:
            now: 現在時刻 (現状は本ロジックでは未使用だが、将来「削除時刻
                をログに含める」拡張のためインタフェースに残してある)。

        Returns:
            削除した bucket 件数。

        ==================================================
        計算量
        ==================================================
        sorted() による ``O(N log N)``。``N`` は bucket 数 (最大 ~10,000)
        なので 1 回あたり数 ms 以下。``_maybe_gc`` 内で「idle 後もなお
        超過」のときのみ呼ばれるので、頻度は低い。

        LRU を選んだ理由:
        - 「最近使われていない」= 「これからも使われない可能性が高い」
          という temporal locality を仮定。Web の rate limit には
          経験的に良くマッチする。
        - 代替案 (FIFO / ランダム) は予測性が低い。
        """
        # 削減目標: max_buckets の RETAIN_RATIO (=0.9) 倍。最低 1。
        # max() で 1 以上を保証するのは ``max_buckets=1`` のような極端な
        # 設定でも 0 件まで削らないため。
        target = max(1, int(self._max_buckets * _CAPACITY_RETAIN_RATIO))
        current = len(self._buckets)
        if current <= target:
            # 既に目標以下なら何もしない。
            return 0

        to_remove = current - target

        # last_seen 昇順 (= 古い順) でソートし、先頭 to_remove 件を抽出。
        # ``sorted`` は新リストを返す (元 dict は破壊しない)。
        # ``key=lambda kv: kv[1].last_seen`` は dict.items() の (key, value)
        # ペアから value.last_seen をソートキーに取り出す関数。
        sorted_items = sorted(
            self._buckets.items(), key=lambda kv: kv[1].last_seen
        )
        victims = sorted_items[:to_remove]

        # 削除フェーズ。_b はアンダースコア始まりで「使わない変数」を明示。
        for k, _b in victims:
            del self._buckets[k]

        evicted = len(victims)
        self._eviction_count_total += evicted
        logger.info(
            "rate_limit.bucket_eviction",
            extra={
                "event": "rate_limit.bucket_eviction",
                "evicted": evicted,
                "remaining": len(self._buckets),
                "reason": "capacity",
                "max_buckets": self._max_buckets,
            },
        )
        return evicted


# ``__all__`` を定義しておくと ``from rate_limit import *`` での
# 公開シンボル一覧を明示できる (PEP 8 推奨)。
# 公開しないシンボル (_Bucket, _CAPACITY_RETAIN_RATIO 等) は含めない。
__all__ = [
    "DEFAULT_BUCKET_TTL_SEC",
    "DEFAULT_GC_PROBABILITY_INV",
    "DEFAULT_MAX_BUCKETS",
    "RateLimiter",
]
