"""Generate valid inputs and retain only reference/model behavioral divergences."""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

from env_config import ROOT, load_env_file
from extract_function import function_name_from_signature
from generate_candidates import chat_completion, extract_json_object, render_template
from judge_problem import judge, load_problem, run_case
from validate_problem import canonical, jsonable


def solver_output(eval_report: dict[str, Any], model: str) -> str:
    for row in eval_report.get("results", []):
        if row.get("model") == model and isinstance(row.get("output"), str):
            return row["output"]
    raise ValueError(f"no solver output for model {model}")


def candidate_tests(raw: str, arg_names: set[str]) -> list[dict[str, Any]]:
    value = extract_json_object(raw)
    tests = value.get("tests")
    if not isinstance(tests, list):
        raise ValueError("generated JSON must contain tests array")
    accepted = []
    seen = set()
    for item in tests:
        kwargs = item.get("kwargs") if isinstance(item, dict) else None
        if not isinstance(kwargs, dict) or set(kwargs) != arg_names or not jsonable(kwargs):
            continue
        key = canonical(kwargs)
        if key not in seen:
            seen.add(key)
            accepted.append(kwargs)
    return accepted


def mined_problem(problem: dict[str, Any], kwargs_list: list[dict[str, Any]], timeout: float) -> tuple[dict[str, Any], list[str]]:
    function_name = function_name_from_signature(problem["signature"])
    tests = []
    errors = []
    for index, kwargs in enumerate(kwargs_list):
        reference = run_case(problem["reference_solution"], function_name, kwargs, timeout)
        if reference.get("status") != "ok" or not jsonable(reference.get("value")):
            errors.append(f"generated-{index}: reference rejected input")
            continue
        tests.append({"id": f"m-{index}", "kwargs": kwargs, "expected": reference["value"]})
    trial = copy.deepcopy(problem)
    trial["public_tests"] = []
    trial["hidden_tests"] = tests
    return trial, errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Mine new counterexamples against a saved platform-compatible solver output.")
    parser.add_argument("--problem", required=True)
    parser.add_argument("--eval-report", required=True)
    parser.add_argument("--solver-model", required=True)
    parser.add_argument("--test-model", default="gpt-5.5")
    parser.add_argument("--base-url", default="https://www.niubiapi.com/v1")
    parser.add_argument("--env-file", default=str(ROOT / ".env.generator"))
    parser.add_argument("--count", type=int, default=24)
    parser.add_argument("--api-timeout", type=float, default=70)
    parser.add_argument("--case-timeout", type=float, default=2)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    load_env_file(args.env_file)
    problem = load_problem(Path(args.problem))
    output = solver_output(json.loads(Path(args.eval_report).read_text(encoding="utf-8")), args.solver_model)
    function_name = function_name_from_signature(problem["signature"])
    signature_head = problem["signature"].split("(", 1)[1].rsplit(")", 1)[0]
    arg_names = {part.strip().split(":", 1)[0].strip() for part in signature_head.split(",") if part.strip()}
    template = (ROOT / "prompts" / "generate_counterexample_inputs.txt").read_text(encoding="utf-8")
    prompt = render_template(
        template,
        {
            "count": str(args.count),
            "statement": str(problem.get("statement", "")),
            "input_desc": str(problem.get("input_desc", "")),
            "output_desc": str(problem.get("output_desc", "")),
            "signature": str(problem.get("signature", "")),
            "solver_code": output,
        },
    )
    raw = chat_completion(
        prompt, args.test_model, args.base_url, __import__("os").environ["OPENAI_API_KEY"], 0.2, 1.0, 4096, args.api_timeout, True
    )
    kwargs_list = candidate_tests(raw, arg_names)
    trial, errors = mined_problem(problem, kwargs_list, args.case_timeout)
    report = judge(trial, output, args.case_timeout, check_forbidden=True, wall_timeout=10)
    divergences = [case for case in report["cases"] if case.get("result") != "passed"]
    result = {
        "problem_id": problem["id"],
        "solver_model": args.solver_model,
        "generated_count": len(kwargs_list),
        "reference_errors": errors,
        "divergences": divergences,
        "raw_generator_output": raw,
    }
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
