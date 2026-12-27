from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

DEFAULT_ENDPOINTS = [
    "/health",
    "/api/v1/sync/status",
    "/api/v1/transactions?page=1&page_size=50",
]

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[1] / "logs"


@dataclass
class BaselineReport:
    started_at: str
    mode: str
    base_url: str
    duration_seconds: float
    concurrency: int
    timeout_seconds: float
    endpoints: list[str]
    requests_total: int
    requests_success: int
    success_rate_pct: float
    requests_per_second: float
    latency_ms_p50: float
    latency_ms_p95: float
    latency_ms_p99: float
    status_codes: dict[str, int]
    error_samples: list[str]


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0

    if pct <= 0:
        return sorted_values[0]
    if pct >= 100:
        return sorted_values[-1]

    rank = (pct / 100) * (len(sorted_values) - 1)
    low = int(rank)
    high = min(low + 1, len(sorted_values) - 1)
    fraction = rank - low
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * fraction


async def _run_worker(
    client: httpx.AsyncClient,
    endpoints: list[str],
    deadline: float,
    latencies_ms: list[float],
    status_codes: Counter[str],
    errors: list[str],
) -> None:
    index = 0
    while time.perf_counter() < deadline:
        endpoint = endpoints[index % len(endpoints)]
        index += 1

        started = time.perf_counter()
        try:
            response = await client.get(endpoint)
            status_codes[str(response.status_code)] += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{type(exc).__name__}: {exc}")
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000
            latencies_ms.append(elapsed_ms)


async def _build_client(
    *,
    in_process: bool,
    base_url: str,
    timeout_seconds: float,
) -> httpx.AsyncClient:
    if in_process:
        from app.main import app

        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://in-process",
            timeout=timeout_seconds,
        )

    return httpx.AsyncClient(base_url=base_url, timeout=timeout_seconds)


async def run_baseline(
    *,
    in_process: bool,
    base_url: str,
    duration_seconds: float,
    concurrency: int,
    timeout_seconds: float,
    endpoints: list[str],
) -> BaselineReport:
    latencies_ms: list[float] = []
    status_codes: Counter[str] = Counter()
    errors: list[str] = []

    started_at = datetime.now(tz=UTC).isoformat()
    deadline = time.perf_counter() + duration_seconds

    client = await _build_client(
        in_process=in_process,
        base_url=base_url,
        timeout_seconds=timeout_seconds,
    )

    async with client:
        tasks = [
            asyncio.create_task(
                _run_worker(
                    client=client,
                    endpoints=endpoints,
                    deadline=deadline,
                    latencies_ms=latencies_ms,
                    status_codes=status_codes,
                    errors=errors,
                )
            )
            for _ in range(concurrency)
        ]
        await asyncio.gather(*tasks)

    latencies_ms.sort()
    requests_total = len(latencies_ms)
    requests_success = sum(
        count for code, count in status_codes.items() if str(code).startswith("2")
    )

    success_rate_pct = (requests_success / requests_total * 100.0) if requests_total else 0.0
    requests_per_second = requests_total / duration_seconds if duration_seconds > 0 else 0.0

    return BaselineReport(
        started_at=started_at,
        mode="in-process" if in_process else "http",
        base_url=base_url,
        duration_seconds=duration_seconds,
        concurrency=concurrency,
        timeout_seconds=timeout_seconds,
        endpoints=endpoints,
        requests_total=requests_total,
        requests_success=requests_success,
        success_rate_pct=round(success_rate_pct, 2),
        requests_per_second=round(requests_per_second, 2),
        latency_ms_p50=round(_percentile(latencies_ms, 50), 2),
        latency_ms_p95=round(_percentile(latencies_ms, 95), 2),
        latency_ms_p99=round(_percentile(latencies_ms, 99), 2),
        status_codes=dict(status_codes),
        error_samples=errors[:10],
    )


def _default_output_path() -> Path:
    stamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
    return DEFAULT_OUTPUT_DIR / f"load_baseline_{stamp}.json"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a lightweight performance/load baseline for Balance endpoints."
    )
    parser.add_argument("--in-process", action="store_true", help="Run against FastAPI app via ASGI transport")
    parser.add_argument("--base-url", default="http://localhost:8000", help="Base URL for HTTP mode")
    parser.add_argument("--duration", type=float, default=10.0, help="Duration in seconds")
    parser.add_argument("--concurrency", type=int, default=16, help="Concurrent workers")
    parser.add_argument("--timeout", type=float, default=5.0, help="Per-request timeout in seconds")
    parser.add_argument(
        "--endpoint",
        action="append",
        dest="endpoints",
        default=[],
        help="Endpoint path to include. Repeat multiple times.",
    )
    parser.add_argument("--output", type=Path, default=None, help="Path to write JSON report")
    return parser.parse_args()


def _print_summary(report: BaselineReport) -> None:
    print("Load baseline complete")
    print(f"Mode: {report.mode}")
    print(f"Requests: {report.requests_total}")
    print(f"Success rate: {report.success_rate_pct}%")
    print(f"RPS: {report.requests_per_second}")
    print(
        "Latency ms p50/p95/p99: "
        f"{report.latency_ms_p50}/{report.latency_ms_p95}/{report.latency_ms_p99}"
    )
    if report.error_samples:
        print(f"Sample errors ({len(report.error_samples)}):")
        for item in report.error_samples:
            print(f"- {item}")


async def _amain() -> int:
    args = parse_args()

    if args.duration <= 0:
        raise ValueError("--duration must be > 0")
    if args.concurrency <= 0:
        raise ValueError("--concurrency must be > 0")

    endpoints = args.endpoints or list(DEFAULT_ENDPOINTS)
    report = await run_baseline(
        in_process=args.in_process,
        base_url=args.base_url,
        duration_seconds=args.duration,
        concurrency=args.concurrency,
        timeout_seconds=args.timeout,
        endpoints=endpoints,
    )

    output_path = args.output or _default_output_path()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(asdict(report), indent=2))

    _print_summary(report)
    print(f"Report: {output_path}")
    return 0


def main() -> int:
    try:
        return asyncio.run(_amain())
    except Exception as exc:  # noqa: BLE001
        print(f"Load baseline failed: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
