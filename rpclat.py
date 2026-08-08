"""Measure JSON-RPC latency and block freshness across endpoints."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from rpclat_store import connect, recent_runs, save_run

DEFAULT_SAMPLES = 5
DEFAULT_TIMEOUT = 3.0
DEFAULT_DB = "rpclat.sqlite3"
BLOCK_METHOD = "eth_blockNumber"


@dataclass(frozen=True)
class Endpoint:
    name: str
    url: str


@dataclass(frozen=True)
class Sample:
    ok: bool
    latency_ms: float
    block: int | None = None
    error: str | None = None


def load_endpoints(path: Path) -> list[Endpoint]:
    """Read an endpoint list where each line is a bare URL or 'name url'."""
    endpoints: list[Endpoint] = []
    seen: set[str] = set()
    text = path.read_text(encoding="utf-8")
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) == 1:
            name, url = parts[0], parts[0]
        elif len(parts) == 2:
            name, url = parts
        else:
            raise ValueError(f"line {lineno}: expected 'name url' or a bare url")
        if name in seen:
            raise ValueError(f"line {lineno}: duplicate endpoint name {name!r}")
        seen.add(name)
        endpoints.append(Endpoint(name=name, url=url))
    if not endpoints:
        raise ValueError(f"no endpoints found in {path}")
    return endpoints


def build_request(payload_id: int, method: str = BLOCK_METHOD) -> bytes:
    payload = {"jsonrpc": "2.0", "id": payload_id, "method": method, "params": []}
    return json.dumps(payload).encode("utf-8")


def parse_block(result: object) -> int:
    """Convert a hex quantity such as '0x14a1f3f' into an integer."""
    if not isinstance(result, str) or not result.startswith("0x"):
        raise ValueError(f"unexpected block result: {result!r}")
    return int(result, 16)


def post_json(url: str, body: bytes, timeout: float) -> dict:
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "rpclat/0.1"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def probe_once(endpoint: Endpoint, timeout: float, payload_id: int) -> Sample:
    body = build_request(payload_id)
    started = time.perf_counter()
    try:
        payload = post_json(endpoint.url, body, timeout)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return Sample(ok=False, latency_ms=0.0, error=f"transport: {exc}")
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    if not isinstance(payload, dict):
        return Sample(ok=False, latency_ms=elapsed_ms, error="response is not an object")
    if payload.get("error"):
        return Sample(ok=False, latency_ms=elapsed_ms, error=str(payload["error"]))
    try:
        block = parse_block(payload.get("result"))
    except ValueError as exc:
        return Sample(ok=False, latency_ms=elapsed_ms, error=str(exc))
    return Sample(ok=True, latency_ms=elapsed_ms, block=block)


def probe_endpoint(endpoint: Endpoint, samples: int, timeout: float) -> list[Sample]:
    return [probe_once(endpoint, timeout, index + 1) for index in range(samples)]


def summarize(endpoint: Endpoint, samples: list[Sample]) -> dict:
    """Reduce raw samples into one report row."""
    ok = [sample for sample in samples if sample.ok]
    latencies = [sample.latency_ms for sample in ok]
    blocks = [sample.block for sample in ok if sample.block is not None]
    return {
        "endpoint": endpoint.name,
        "url": endpoint.url,
        "samples": len(samples),
        "successes": len(ok),
        "median_ms": round(statistics.median(latencies), 2) if latencies else None,
        "min_ms": round(min(latencies), 2) if latencies else None,
        "max_ms": round(max(latencies), 2) if latencies else None,
        "block": max(blocks) if blocks else None,
        "lag": None,
        "errors": [sample.error for sample in samples if not sample.ok],
    }


def apply_lag(rows: list[dict]) -> int | None:
    """Fill in the block lag column relative to the freshest endpoint."""
    blocks = [row["block"] for row in rows if row["block"] is not None]
    best = max(blocks) if blocks else None
    for row in rows:
        if best is None or row["block"] is None:
            row["lag"] = None
        else:
            row["lag"] = best - row["block"]
    return best


def format_ms(value) -> str:
    return "-" if value is None else f"{value:.2f}"


def render_table(rows: list[dict]) -> str:
    header = (
        f"{'endpoint':<16}{'ok':>7}{'median':>9}"
        f"{'min':>9}{'max':>9}{'block':>12}{'lag':>6}"
    )
    lines = [header, "-" * len(header)]
    for row in rows:
        block = "-" if row["block"] is None else row["block"]
        lag = "-" if row["lag"] is None else row["lag"]
        lines.append(
            f"{row['endpoint']:<16}"
            f"{row['successes']}/{row['samples']:>4}"
            f"{format_ms(row['median_ms']):>9}"
            f"{format_ms(row['min_ms']):>9}"
            f"{format_ms(row['max_ms']):>9}"
            f"{block:>12}"
            f"{lag:>6}"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rpclat",
        description="Probe JSON-RPC latency and block freshness.",
    )
    parser.add_argument("endpoints", nargs="?", type=Path, help="file with one endpoint per line")
    parser.add_argument("--samples", type=int, default=DEFAULT_SAMPLES, help="calls per endpoint")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="per-request timeout")
    parser.add_argument("--db", default=DEFAULT_DB, help="sqlite file for run history")
    parser.add_argument("--json", action="store_true", dest="as_json", help="emit JSON summary")
    parser.add_argument("--history", type=int, metavar="N", help="print the last N stored runs")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.history is not None:
        if args.history < 1:
            parser.error("--history must be at least 1")
        conn = connect(args.db)
        try:
            rows = recent_runs(conn, args.history)
        finally:
            conn.close()
        for row in rows:
            print(
                f"{row['recorded_at']}  {row['endpoint']:<16} "
                f"{row['successes']}/{row['samples']}  {row['median_ms']}"
            )
        return 0
    if args.endpoints is None:
        parser.error("an endpoints file is required unless --history is used")
    if args.samples < 1:
        parser.error("--samples must be at least 1")
    try:
        endpoints = load_endpoints(args.endpoints)
    except (OSError, ValueError) as exc:
        print(f"rpclat: {exc}", file=sys.stderr)
        return 2
    rows = []
    for endpoint in endpoints:
        samples = probe_endpoint(endpoint, args.samples, args.timeout)
        rows.append(summarize(endpoint, samples))
    best_block = apply_lag(rows)
    conn = connect(args.db)
    try:
        for row in rows:
            save_run(conn, row)
    finally:
        conn.close()
    if args.as_json:
        print(json.dumps({"best_block": best_block, "endpoints": rows}, indent=2))
    else:
        print(render_table(rows))
    return 0 if all(row["successes"] > 0 for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
