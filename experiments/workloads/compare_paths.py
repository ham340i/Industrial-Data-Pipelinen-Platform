# AI contribution: 50% or more AI-generated
"""Bounded Docker runner for #146. Emit raw JSON; never accept output paths."""

from __future__ import annotations

import argparse
import hashlib
from importlib.metadata import version
import json
import logging
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
from time import perf_counter
from typing import Any

from experiments.workloads.benchmark import optional_text

ROOT = Path(__file__).resolve().parents[2]
SIZES = (50_000, 150_000, 2_000_000)
PATHS = ("table", "frame_native")
TIMEOUT = 300
logger = logging.getLogger(__name__)


def row_argument(rows: int) -> str:
    """Return only fixed subprocess arguments, never caller-supplied text."""
    if type(rows) is not int:
        raise ValueError("Unsupported benchmark row count")
    if rows == 1000:
        return "1000"
    if rows == 50_000:
        return "50000"
    if rows == 150_000:
        return "150000"
    if rows == 2_000_000:
        return "2000000"
    raise ValueError("Unsupported benchmark row count")


def path_argument(path: str) -> str:
    if path == "table":
        return "table"
    if path == "frame_native":
        return "frame_native"
    raise ValueError("Unsupported benchmark execution path")


def child_peak_rss() -> float:
    if sys.platform != "linux":
        raise RuntimeError("Child peak RSS requires Linux")
    import resource

    return resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024


def supervise(rows: int, path: str) -> dict[str, Any]:
    """One fresh child; record its OS RSS even if it fails or times out."""
    if rows not in (1000, *SIZES) or path not in PATHS:
        raise ValueError("Unsupported benchmark case")
    command = [
        sys.executable,
        "-m",
        "experiments.workloads.execution_paths",
        "--rows",
        row_argument(rows),
        "--path",
        path_argument(path),
    ]
    started = perf_counter()
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=TIMEOUT
        )
    except subprocess.TimeoutExpired:
        return {
            "status": "timeout",
            "input_rows": rows,
            "path": path,
            "worker_seconds": perf_counter() - started,
            "worker_peak_rss_mib": child_peak_rss(),
            "correctness": "not_verified",
        }
    elapsed = perf_counter() - started
    if completed.returncode == 0:
        result: dict[str, Any] = json.loads(completed.stdout)
    else:
        try:
            result = json.loads(completed.stdout)
        except (ValueError, TypeError):
            result = {
                "status": "failed",
                "input_rows": rows,
                "path": path,
                "correctness": "not_verified",
            }
        result["returncode"] = completed.returncode
    result["worker_seconds"] = elapsed
    result["os_child_peak_rss_mib"] = child_peak_rss()
    return result


def docker_trial(rows: int, path: str, revision: str) -> dict[str, Any]:
    command = [
        "docker",
        "create",
        "--network",
        "none",
        "--cpus=2",
        "--memory=4g",
        "--memory-swap=4g",
        "--pids-limit=256",
        "-e",
        "POLARS_MAX_THREADS=2",
        "--mount",
        f"type=bind,source={ROOT},target=/review,readonly",
        "--workdir",
        "/review",
        "lps-execution-benchmark",
        "python",
        "-m",
        "experiments.workloads.compare_paths",
        "--supervise",
        "--rows",
        row_argument(rows),
        "--path",
        path_argument(path),
    ]
    container = subprocess.check_output(command, text=True).strip()
    started = perf_counter()
    try:
        inspected = json.loads(
            subprocess.check_output(["docker", "inspect", container], text=True)
        )[0]
        try:
            completed = subprocess.run(
                ["docker", "start", "--attach", container],
                capture_output=True,
                text=True,
                timeout=TIMEOUT + 30,
            )
            if completed.returncode == 0:
                result: dict[str, Any] = json.loads(completed.stdout)
            else:
                result = {
                    "status": "container_failed",
                    "input_rows": rows,
                    "path": path,
                    "correctness": "not_verified",
                }
        except subprocess.TimeoutExpired:
            subprocess.run(
                ["docker", "kill", container], capture_output=True, check=False
            )
            result = {
                "status": "container_timeout",
                "input_rows": rows,
                "path": path,
                "correctness": "not_verified",
            }
        state = json.loads(
            subprocess.check_output(["docker", "inspect", container], text=True)
        )[0]["State"]
        result.update(
            {
                "container_seconds": perf_counter() - started,
                "container_exit_code": state["ExitCode"],
                "oom_killed": state["OOMKilled"],
                "source_revision": revision,
                "container_image_id": inspected["Image"],
                "docker_constraints": {
                    k: inspected["HostConfig"][k]
                    for k in (
                        "NanoCpus",
                        "Memory",
                        "MemorySwap",
                        "PidsLimit",
                        "NetworkMode",
                    )
                },
            }
        )
        return result
    finally:
        # ID comes only from our docker create, never an existing stack.
        subprocess.run(
            ["docker", "rm", "--force", container], capture_output=True, check=True
        )


def summary(runs: list[dict[str, Any]]) -> dict[str, Any]:
    result = {}
    for rows in sorted({run["input_rows"] for run in runs}):
        for path in PATHS:
            selected = [
                run for run in runs if run["input_rows"] == rows and run["path"] == path
            ]
            passed = [run for run in selected if run["status"] == "succeeded"]
            result[f"{rows}/{path}"] = {
                "attempts": len(selected),
                "succeeded": len(passed),
                "failures": [
                    run["status"] for run in selected if run["status"] != "succeeded"
                ],
                "metrics": {
                    metric: {
                        "min": min(values),
                        "median": statistics.median(values),
                        "max": max(values),
                    }
                    for metric in (
                        "execution_seconds",
                        "execution_peak_rss_mib",
                        "os_child_peak_rss_mib",
                        "input_rows_per_second",
                    )
                    if (values := [run[metric] for run in passed])
                },
            }
    return result


def machine() -> dict[str, Any]:
    return {
        "python": platform.python_version(),
        "kernel": platform.release(),
        "platform": platform.system(),
        "machine": platform.machine(),
        "logical_cpus": os.cpu_count(),
        "polars_threads": os.environ.get("POLARS_MAX_THREADS"),
        "cpu_model": next(
            (
                line.split(":", 1)[1].strip()
                for line in (optional_text("/proc/cpuinfo") or "").splitlines()
                if line.startswith("model name")
            ),
            "unavailable",
        ),
        "versions": {name: version(name) for name in ("polars", "pyarrow", "pydantic")},
    }


def collect_trials(
    sizes: tuple[int, ...], repeats: int, revision: str
) -> list[dict[str, Any]]:
    runs = []
    for repeat in range(repeats):
        for rows in sizes:
            for path in PATHS if repeat % 2 == 0 else reversed(PATHS):
                logger.info("Trial %d/%d: %s rows, %s", repeat + 1, repeats, rows, path)
                result = docker_trial(rows, path, revision)
                result["repeat"] = repeat + 1
                runs.append(result)
    return runs


def verify_parity(runs: list[dict[str, Any]], sizes: tuple[int, ...]) -> None:
    for rows in sizes:
        passed = [
            r for r in runs if r["input_rows"] == rows and r["status"] == "succeeded"
        ]
        if len({r["output_sha256"] for r in passed}) > 1:
            raise AssertionError("Output fingerprints differ across paths/repeats")
        if len({json.dumps(r["events"]) for r in passed}) > 1:
            raise AssertionError("Lifecycle events differ across paths/repeats")


def report_for(sizes: tuple[int, ...], repeats: int, revision: str) -> dict[str, Any]:
    runs = collect_trials(sizes, repeats, revision)
    verify_parity(runs, sizes)
    files = ("execution_paths.py", "compare_paths.py")
    return {
        "schema_version": 1,
        "issue": 146,
        "source_revision": revision,
        "repeats": repeats,
        "rows": list(sizes),
        "paths": list(PATHS),
        "runs": runs,
        "summary": summary(runs),
        "source_sha256": {
            name: hashlib.sha256(
                Path(__file__).with_name(name).read_bytes()
            ).hexdigest()
            for name in files
        },
        "lock_sha256": hashlib.sha256(
            (ROOT / "requirements.lock").read_bytes()
        ).hexdigest(),
        "all_correct": all(
            r["status"] == "succeeded" and r["correctness"] == "passed" for r in runs
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--supervise", action="store_true")
    parser.add_argument("--rows", type=int, choices=(1000, *SIZES))
    parser.add_argument("--path", choices=PATHS)
    parser.add_argument("--repeats", type=int, choices=(1, 3, 5), default=3)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    if args.supervise:
        if args.rows is None or args.path is None or sys.platform != "linux":
            parser.error("Supervision requires a Linux worker, row size and path")
        result = supervise(args.rows, args.path)
        result["environment"] = machine()
        print(json.dumps(result))
        return
    if args.rows is not None or args.path is not None:
        parser.error("Host runs use all requested sizes; use --smoke for a small check")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    report = report_for(
        (1000,) if args.smoke else SIZES, 1 if args.smoke else args.repeats, revision
    )
    sys.stdout.write(json.dumps(report, indent=2) + "\n")
    if not report["all_correct"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
