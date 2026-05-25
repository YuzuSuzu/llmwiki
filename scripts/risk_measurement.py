"""T24-BV-5: RISK 測定スクリプト (N=100 連続 /ask 呼出)。

同一質問を 100 回連続で /ask に投げ、audit_log から
latency_ms / hit_count / fallback / model / status の分布を集計する。
PoC 評価指標として運用判断材料に使う。

Usage:
    python scripts/risk_measurement.py --n 100 --question "賢者がタイトルの本を教えて"

Output:
    - state/risk_measurement_<timestamp>.json
    - stdout: 集計サマリ (p50/p95/p99 latency, hit_count 分布, fallback rate)
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

# ログ設定
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)


_CSRF_META_RE = __import__("re").compile(
    r'<meta\s+name="csrf-token"\s+content="([^"]+)"', flags=__import__("re").IGNORECASE
)


def login(client: httpx.Client, base: str, username: str, password: str) -> str:
    """ログインして session cookie を確立し、CSRF token を /ask GET から取得する。

    Returns:
        CSRF token (X-CSRF-Token ヘッダ用)。
    """
    resp = client.post(
        f"{base}/login",
        data={"username": username, "password": password, "next": "/ask"},
        follow_redirects=False,
    )
    if resp.status_code not in (200, 302, 303):
        raise RuntimeError(f"login failed: HTTP {resp.status_code}")
    logger.info("login ok (cookie established)")
    # CSRF token を /ask の meta tag から取得
    ask_html = client.get(f"{base}/ask")
    if ask_html.status_code != 200:
        raise RuntimeError(f"GET /ask failed: HTTP {ask_html.status_code}")
    match = _CSRF_META_RE.search(ask_html.text)
    if not match:
        raise RuntimeError("csrf-token meta not found in /ask HTML")
    token = match.group(1)
    logger.info("csrf token acquired (len=%d)", len(token))
    return token


def ask_once(
    client: httpx.Client, base: str, question: str, csrf_token: str
) -> tuple[int, float]:
    """1 回 /ask を呼び、HTTP status と elapsed_ms を返す。"""
    start = time.monotonic()
    resp = client.post(
        f"{base}/ask",
        data={"question": question},
        headers={"X-CSRF-Token": csrf_token},
        timeout=120.0,
    )
    elapsed_ms = (time.monotonic() - start) * 1000
    return resp.status_code, elapsed_ms


def collect_audit_meta(db_path: Path, since_ts: str, limit: int) -> list[dict]:
    """audit_log から since_ts 以降の ask 'ok' entry の metadata を抽出。"""
    con = sqlite3.connect(str(db_path))
    cur = con.execute(
        "SELECT ts, allowed, metadata FROM audit_log "
        "WHERE action='ask' AND ts >= ? "
        "AND metadata LIKE '%phase%' "  # phase=ask が含まれる ok レコードのみ
        "ORDER BY ts DESC LIMIT ?",
        (since_ts, limit),
    )
    rows: list[dict] = []
    for ts, allowed, meta_json in cur:
        try:
            meta = json.loads(meta_json) if meta_json else {}
        except json.JSONDecodeError:
            meta = {}
        if meta.get("phase") != "ask":
            continue
        meta["_ts"] = ts
        meta["_allowed"] = allowed
        rows.append(meta)
    con.close()
    return rows


def summarize(records: list[dict]) -> dict:
    """latency / hit_count / fallback / status を集計する。"""
    if not records:
        return {"n": 0}
    latencies = [int(r.get("latency_ms", 0)) for r in records if "latency_ms" in r]
    hit_counts = [int(r.get("hit_count", 0)) for r in records if "hit_count" in r]
    fallbacks = [bool(r.get("fallback", False)) for r in records]
    statuses = [str(r.get("status", "unknown")) for r in records]
    models = [str(r.get("model", "unknown")) for r in records]

    def percentile(values: list[int], p: float) -> float:
        if not values:
            return 0.0
        sorted_v = sorted(values)
        k = (len(sorted_v) - 1) * p
        f = int(k)
        c = min(f + 1, len(sorted_v) - 1)
        if f == c:
            return float(sorted_v[f])
        return sorted_v[f] + (sorted_v[c] - sorted_v[f]) * (k - f)

    return {
        "n": len(records),
        "latency_ms": {
            "p50": percentile(latencies, 0.5),
            "p95": percentile(latencies, 0.95),
            "p99": percentile(latencies, 0.99),
            "mean": (statistics.mean(latencies) if latencies else 0),
            "max": max(latencies) if latencies else 0,
            "min": min(latencies) if latencies else 0,
        },
        "hit_count": {
            "mean": statistics.mean(hit_counts) if hit_counts else 0,
            "min": min(hit_counts) if hit_counts else 0,
            "max": max(hit_counts) if hit_counts else 0,
        },
        "fallback_rate": (
            sum(1 for f in fallbacks if f) / len(fallbacks) if fallbacks else 0
        ),
        "status_dist": {s: statuses.count(s) for s in set(statuses)},
        "model_dist": {m: models.count(m) for m in set(models)},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="T24-BV-5 RISK 測定")
    parser.add_argument("--n", type=int, default=100, help="試行回数")
    parser.add_argument("--question", default="賢者がタイトルの本を教えて")
    parser.add_argument("--base", default="http://127.0.0.1:8443")
    parser.add_argument("--username", default="jingu")
    parser.add_argument("--password", default="ChangeMe!2026")
    parser.add_argument("--db", default="state/index.db")
    parser.add_argument("--out", default="state")
    args = parser.parse_args()

    db_path = Path(args.db).resolve()
    if not db_path.exists():
        logger.error("DB not found: %s", db_path)
        return 2

    start_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    logger.info(
        "RISK measurement start: N=%d base=%s question=%r",
        args.n, args.base, args.question,
    )

    http_results: list[dict] = []
    with httpx.Client(timeout=120.0, follow_redirects=False) as client:
        csrf_token = login(client, args.base, args.username, args.password)
        for i in range(args.n):
            try:
                status, elapsed = ask_once(
                    client, args.base, args.question, csrf_token
                )
                http_results.append(
                    {"i": i + 1, "status": status, "elapsed_ms": elapsed}
                )
                if (i + 1) % 10 == 0:
                    logger.info(
                        "progress %d/%d: last_status=%d elapsed=%.0fms",
                        i + 1, args.n, status, elapsed,
                    )
            except Exception as exc:
                logger.warning("call %d failed: %s", i + 1, exc)
                http_results.append({"i": i + 1, "error": str(exc)[:200]})

    logger.info("all %d calls done; collecting audit_log...", args.n)
    time.sleep(2)  # audit_log 反映待ち
    audit_records = collect_audit_meta(db_path, start_iso, args.n * 3)
    summary = summarize(audit_records)
    http_status_dist = {
        s: sum(1 for r in http_results if r.get("status") == s)
        for s in {r.get("status") for r in http_results if "status" in r}
    }

    report = {
        "config": {
            "n": args.n,
            "question": args.question,
            "base": args.base,
            "start_ts": start_iso,
            "end_ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
        },
        "http_status_dist": http_status_dist,
        "http_elapsed_ms": summarize_elapsed(
            [r["elapsed_ms"] for r in http_results if "elapsed_ms" in r]
        ),
        "audit_summary": summary,
    }
    out_path = Path(args.out) / f"risk_measurement_{int(time.time())}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("report written: %s", out_path)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def summarize_elapsed(values: list[float]) -> dict:
    """HTTP 経過時間の集計。"""
    if not values:
        return {}
    sorted_v = sorted(values)

    def pct(p: float) -> float:
        k = (len(sorted_v) - 1) * p
        f = int(k)
        c = min(f + 1, len(sorted_v) - 1)
        if f == c:
            return float(sorted_v[f])
        return sorted_v[f] + (sorted_v[c] - sorted_v[f]) * (k - f)

    return {
        "n": len(values),
        "p50": pct(0.5),
        "p95": pct(0.95),
        "p99": pct(0.99),
        "mean": statistics.mean(values),
        "min": min(values),
        "max": max(values),
    }


if __name__ == "__main__":
    sys.exit(main())
