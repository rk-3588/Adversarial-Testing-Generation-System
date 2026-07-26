"""Evaluate candidate problems with the exact CodeSetArena chat request shape."""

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

from env_config import load_env_file
from judge_problem import judge, load_problem
from model_config import FORMAL_SOLVER_REQUEST_TIMEOUT_MS, TARGET_MODELS


ROOT = Path(__file__).resolve().parent.parent


def compact_examples(tests: list[dict[str, Any]]) -> str:
    return "\n".join(
        "输入："
        + json.dumps(test["kwargs"], ensure_ascii=False, separators=(",", ":"))
        + "；输出："
        + json.dumps(test["expected"], ensure_ascii=False, separators=(",", ":"))
        + "。"
        for test in tests
    )


def platform_prompt(problem: dict[str, Any]) -> str:
    statement = str(problem.get("statement", "")).rstrip()
    statement += "\n\n输入：" + str(problem.get("input_desc", ""))
    statement += "\n输出：" + str(problem.get("output_desc", ""))
    template = (ROOT / "prompts" / "solve_problem_platform.txt").read_text(encoding="utf-8")
    return (
        template.replace("{{statement}}", statement)
        .replace("{{public_examples}}", compact_examples(problem.get("public_tests", [])))
        .replace("{{signature}}", str(problem.get("signature", "")))
    )


def request_body(model: str, prompt: str) -> dict[str, Any]:
    # This matches CodeSetArena's recorded api_request_raw.body. In particular,
    # do not add max_tokens: the provider's default reasoning cap is observable.
    return {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0,
        "top_p": 1.0,
        "stream": False,
    }


def invoke(base_url: str, api_key: str, body: dict[str, Any], timeout: float) -> tuple[dict[str, Any], float]:
    request = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    started = time.monotonic()
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return payload, round(time.monotonic() - started, 3)


def evaluate_one(problem_path: Path, model: str, base_url: str, api_key: str, timeout: float, case_timeout: float, wall_timeout: float) -> dict[str, Any]:
    problem = load_problem(problem_path)
    prompt = platform_prompt(problem)
    body = request_body(model, prompt)
    row: dict[str, Any] = {
        "problem_id": problem.get("id"),
        "problem_path": str(problem_path),
        "model": model,
        "base_url": base_url,
        "request_body_keys": sorted(body),
        "request_has_max_tokens": "max_tokens" in body,
    }
    try:
        response, latency = invoke(base_url, api_key, body, timeout)
        message = response["choices"][0]["message"]
        output = message.get("content") or ""
        reasoning = message.get("reasoning_content")
        row.update(
            {
                "latency_sec": latency,
                "response_usage": response.get("usage"),
                "finish_reason": response.get("choices", [{}])[0].get("finish_reason"),
                "message_keys": sorted(message),
                "reasoning_content": reasoning,
                "output": output,
                "judge": judge(problem, output, timeout=case_timeout, check_forbidden=True, wall_timeout=wall_timeout),
            }
        )
    except urllib.error.HTTPError as exc:
        row.update({"transport_error": f"HTTP {exc.code} {exc.reason}", "error_body": exc.read().decode("utf-8", errors="replace")})
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
        row["transport_error"] = f"{type(exc).__name__}: {exc}"
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description="Directly evaluate candidates using the platform-compatible request body.")
    parser.add_argument("--problems", nargs="+", required=True, help="Candidate JSON paths")
    parser.add_argument("--models", default=",".join(TARGET_MODELS))
    parser.add_argument("--env-file", default=str(ROOT / ".env.solvers"))
    parser.add_argument("--request-timeout", type=float, default=FORMAL_SOLVER_REQUEST_TIMEOUT_MS / 1000)
    parser.add_argument("--case-timeout", type=float, default=2.0)
    parser.add_argument("--wall-timeout", type=float, default=10.0)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    load_env_file(args.env_file)
    base_url = os.environ.get("OPENAI_BASE_URL", "")
    api_key = os.environ.get("OPENAI_API_KEY", "")
    if not base_url or not api_key:
        raise RuntimeError("OPENAI_BASE_URL and OPENAI_API_KEY are required")
    if args.request_timeout <= 0 or args.case_timeout <= 0 or args.wall_timeout <= 0:
        raise ValueError("timeouts must be positive")
    models = [item.strip() for item in args.models.split(",") if item.strip()]
    if not models:
        raise ValueError("at least one model is required")

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    total = len(args.problems) * len(models)
    rows = []
    for problem_path in args.problems:
        for model in models:
            rows.append(
                evaluate_one(Path(problem_path), model, base_url, api_key, args.request_timeout, args.case_timeout, args.wall_timeout)
            )
            # Persist partial evidence so long baseline runs are observable and resumable.
            output_path.write_text(
                json.dumps(
                    {
                        "schema_version": "platform-compatible-eval.v1",
                        "completed": len(rows),
                        "total": total,
                        "complete": False,
                        "results": rows,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
    report = {"schema_version": "platform-compatible-eval.v1", "completed": total, "total": total, "complete": True, "results": rows}
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    sys.stdout.buffer.write((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
