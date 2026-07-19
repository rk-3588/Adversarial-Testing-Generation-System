"""One-off direct evaluator for comparing the unmodified decimal problem."""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from judge_problem import judge, load_problem  # noqa: E402


def load_env(path: Path) -> None:
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ[key.strip()] = value.strip()


def examples(tests: list[dict]) -> str:
    parts: list[str] = []
    for test in tests:
        parts.extend((
            "输入：" + json.dumps(test["kwargs"], ensure_ascii=False, separators=(",", ":")),
            "输出：" + json.dumps(test["expected"], ensure_ascii=False, separators=(",", ":")),
            "",
        ))
    return "\n".join(parts)


def main() -> None:
    run_dir = Path(__file__).resolve().parent
    load_env(ROOT / ".env.solvers")
    problem = load_problem(run_dir / "candidates" / "settle_decimal_original.json")
    prompt = (ROOT / "prompts" / "solve_problem.txt").read_text(encoding="utf-8")
    for key, value in {
        "statement": problem["statement"],
        "input_desc": problem["input_desc"],
        "output_desc": problem["output_desc"],
        "public_examples": examples(problem["public_tests"]),
        "signature": problem["signature"],
    }.items():
        prompt = prompt.replace("{{" + key + "}}", value)

    results = []
    for model in ("deepseek-v4-flash", "qwen3.7-plus", "kimi-k2.7-code"):
        payload = json.dumps({
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.0,
            "top_p": 1.0,
            "max_tokens": 16384,
        }).encode("utf-8")
        request = urllib.request.Request(
            os.environ["OPENAI_BASE_URL"].rstrip("/") + "/chat/completions",
            data=payload,
            headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"], "Content-Type": "application/json"},
            method="POST",
        )
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=70) as response:
                body = json.loads(response.read().decode("utf-8"))
            output = body["choices"][0]["message"]["content"]
            report = judge(problem, output, timeout=2, check_forbidden=True, wall_timeout=10)
            results.append({"model": model, "latency_sec": round(time.monotonic() - started, 3), "judge": report, "output": output})
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, KeyError, ValueError) as exc:
            results.append({"model": model, "latency_sec": round(time.monotonic() - started, 3), "transport_error": f"{type(exc).__name__}: {exc}"})
        (run_dir / "direct-results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
