#!/usr/bin/env python3
"""Pure-stdlib concurrent load test for the orchestrator API.

Usage:
    python backend/scripts/loadtest.py --base-url http://127.0.0.1:8000 --workers 10 --requests 5

Refuses to run against non-localhost targets unless --i-am-sure is given.
"""
from __future__ import annotations

import argparse
import json
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed


def _is_localhost(url: str) -> bool:
    try:
        host = urllib.parse.urlparse(url).hostname or ""
    except Exception:
        return False
    return host in ("localhost", "127.0.0.1", "::1", "0.0.0.0")


def _request(base_url: str, token: str | None, cookie: str | None) -> tuple[float, int | None, str | None]:
    url = base_url.rstrip("/") + "/executions"
    payload = {"prompt": "load test", "mode": "SINGLE", "profile": "BALANCED"}
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if cookie:
        req.add_header("Cookie", cookie)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp.read()
            return (time.perf_counter() - t0) * 1000.0, resp.status, None
    except urllib.error.HTTPError as e:
        try:
            e.read()
        except Exception:
            pass
        return (time.perf_counter() - t0) * 1000.0, e.code, str(e)
    except Exception as e:
        return (time.perf_counter() - t0) * 1000.0, None, str(e)


def main():
    parser = argparse.ArgumentParser(description="Concurrent load test")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--requests", type=int, default=5, help="requests per worker")
    parser.add_argument("--token", default=None)
    parser.add_argument("--cookie", default=None)
    parser.add_argument("--i-am-sure", action="store_true")
    args = parser.parse_args()

    if not _is_localhost(args.base_url) and not args.i_am_sure:
        raise SystemExit("Refusing to run against non-localhost target without --i-am-sure")

    total = args.workers * args.requests
    latencies: list[float] = []
    errors = 0
    lock = threading.Lock()

    def worker():
        nonlocal errors
        for _ in range(args.requests):
            ms, status, err = _request(args.base_url, args.token, args.cookie)
            with lock:
                latencies.append(ms)
                if err is not None or (status is not None and status >= 400):
                    errors += 1

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(worker) for _ in range(args.workers)]
        for f in as_completed(futs):
            f.result()
    elapsed = time.perf_counter() - t0

    latencies.sort()
    def pct(p):
        if not latencies:
            return 0.0
        idx = min(len(latencies) - 1, int(len(latencies) * p / 100.0))
        return latencies[idx]

    print(f"workers={args.workers} requests_per_worker={args.requests} total={total}")
    print(f"elapsed_s={elapsed:.3f} throughput_rps={total / elapsed if elapsed else 0:.2f}")
    print(f"errors={errors} error_rate={errors / total if total else 0:.4f}")
    print(f"p50_ms={pct(50):.2f} p95_ms={pct(95):.2f} p99_ms={pct(99):.2f}")
    if latencies:
        print(f"min_ms={min(latencies):.2f} max_ms={max(latencies):.2f} mean_ms={statistics.mean(latencies):.2f}")


if __name__ == "__main__":
    main()