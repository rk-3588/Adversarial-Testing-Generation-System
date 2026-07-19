"""Replay a CodeSetArena-recorded OpenAI chat request without reshaping its body."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from judge_problem import judge


def load_env(path: Path) -> None:
    for raw in path.read_text(encoding="utf-8").splitlines():
        if "=" not in raw or raw.lstrip().startswith("#"):
            continue
        key, value = raw.split("=", 1)
        os.environ[key.strip()] = value.strip()


def load_run(state_path: Path, problem_id: str, run_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    state = json.loads(state_path.read_text(encoding="utf-8"))
    problem = next((item for item in state.get("problems", []) if item.get("problem_id") == problem_id), None)
    if not isinstance(problem, dict):
        raise ValueError(f"problem not found: {problem_id}")
    run = next((item for item in problem.get("run_records", []) if item.get("run_id") == run_id), None)
    if not isinstance(run, dict):
        raise ValueError(f"run not found: {run_id}")
    return problem, run


def platform_problem(problem: dict[str, Any]) -> dict[str, Any]:
    def parse_cases(raw_cases: list[str], prefix: str) -> list[dict[str, Any]]:
        cases = []
        for index, raw in enumerate(raw_cases):
            item = json.loads(raw)
            cases.append(
                {
                    "id": f"{prefix}-{index}",
                    "kwargs": item["input"]["kwargs"],
                    "expected": item["expected"],
                }
            )
        return cases

    return {
        "id": problem["problem_id"],
        "signature": problem["signature"],
        "reference_solution": problem.get("reference_solution", ""),
        "forbidden": [],
        "public_tests": parse_cases(problem.get("public_tests", []), "p"),
        "hidden_tests": parse_cases(problem.get("author_tests", []), "a"),
    }


def replay(problem: dict[str, Any], run: dict[str, Any], timeout: float) -> dict[str, Any]:
    request_raw = run.get("api_request_raw")
    if not isinstance(request_raw, dict):
        raise ValueError("run has no api_request_raw")
    body = request_raw.get("body")
    url = request_raw.get("url")
    if request_raw.get("method") != "POST" or not isinstance(url, str) or not isinstance(body, dict):
        raise ValueError("api_request_raw is not a supported POST JSON request")
    if "max_tokens" in body:
        raise ValueError("recorded platform body unexpectedly contains max_tokens")

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY is required in the replay environment")
    request = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    started = time.monotonic()
    with urllib.request.urlopen(request, timeout=timeout) as response:
        response_body = json.loads(response.read().decode("utf-8"))
    latency_sec = round(time.monotonic() - started, 3)
    output = response_body["choices"][0]["message"].get("content", "")
    return {
        "run_id": run["run_id"],
        "model": body.get("model"),
        "url": url,
        "request_body": body,
        "latency_sec": latency_sec,
        "response": response_body,
        "judge": judge(platform_problem(problem), output, timeout=2, check_forbidden=False, wall_timeout=10),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay an exact CodeSetArena api_request_raw.body.")
    parser.add_argument("--state", required=True, help="Path to CodeSetArena student-state.json")
    parser.add_argument("--problem-id", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--env-file", default=".env.solvers")
    parser.add_argument("--timeout", type=float, default=70.0)
    parser.add_argument("--output", required=True)
    parser.add_argument("--dry-run", action="store_true", help="Validate and write replay metadata without making an API call.")
    args = parser.parse_args()

    problem, run = load_run(Path(args.state), args.problem_id, args.run_id)
    request_raw = run.get("api_request_raw", {})
    body = request_raw.get("body", {}) if isinstance(request_raw, dict) else {}
    if not isinstance(body, dict) or "max_tokens" in body:
        raise ValueError("expected a recorded body without max_tokens")
    output_path = Path(args.output)
    if args.dry_run:
        result: dict[str, Any] = {
            "dry_run": True,
            "run_id": run["run_id"],
            "url": request_raw.get("url"),
            "request_body": body,
            "has_max_tokens": "max_tokens" in body,
        }
    else:
        load_env(Path(args.env_file))
        try:
            result = replay(problem, run, args.timeout)
        except urllib.error.HTTPError as exc:
            result = {
                "run_id": run["run_id"],
                "error": f"HTTPError: {exc.code} {exc.reason}",
                "error_body": exc.read().decode("utf-8", errors="replace"),
                "request_id": exc.headers.get("x-request-id") or exc.headers.get("request-id"),
            }
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
            result = {"run_id": run["run_id"], "error": f"{type(exc).__name__}: {exc}"}
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
