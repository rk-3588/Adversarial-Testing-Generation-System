"""Import CodeSetArena Stage 1 problems as validated, traceable seed artifacts."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from validate_problem import validate_problem


ROOT = Path(__file__).resolve().parent.parent

WEAKNESS_KEYWORDS = {
    "unicode_normalization": ("unicode", "全角", "零宽", "格式控制", "cf"),
    "decimal_rounding": ("四舍五入", "舍入", "decimal", "精确", "科学计数"),
    "stable_ordering": ("稳定排序", "排序", "并列"),
    "escaped_syntax": ("转义", "嵌套", "引号规则", "字段语法"),
    "state_snapshot": ("快照", "同一时刻", "批量", "顺序更新"),
    "boundary_degeneracy": ("边界", "退化", "空输入", "重复"),
}


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse_cases(raw_cases: list[str], prefix: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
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


def split_platform_statement(statement: str) -> tuple[str, str, str]:
    """Separate the platform's final input/output block for local candidate schema."""
    match = re.match(r"(?s)^(.*)\n\n输入：(.*)\n输出：(.*)$", statement)
    if not match:
        return statement, "", ""
    return match.group(1), match.group(2), match.group(3)


def infer_weaknesses(problem: dict[str, Any]) -> list[str]:
    text = "\n".join(str(problem.get(key, "")) for key in ("statement", "notes", "failure_hypothesis")).lower()
    return [tag for tag, keywords in WEAKNESS_KEYWORDS.items() if any(keyword in text for keyword in keywords)]


def compact_run(run: dict[str, Any]) -> dict[str, Any]:
    request = run.get("api_request_raw") if isinstance(run.get("api_request_raw"), dict) else {}
    response = run.get("api_response_raw") if isinstance(run.get("api_response_raw"), dict) else {}
    return {
        "run_id": run.get("run_id"),
        "model": run.get("model"),
        "base_url": run.get("base_url"),
        "created_at": run.get("created_at"),
        "prompt_template_id": run.get("prompt_template_id"),
        "content_hash": run.get("content_hash"),
        "temperature": run.get("temperature"),
        "top_p": run.get("top_p"),
        "api_status": run.get("api_status"),
        "api_error": run.get("api_error"),
        "verdict": run.get("verdict"),
        "request_body": request.get("body"),
        "response_meta": {
            key: response.get(key)
            for key in ("id", "model", "created", "created_at", "usage")
            if key in response
        },
        "raw_response": run.get("raw_response", ""),
        "extracted_code": run.get("extracted_code", ""),
        "test_results": run.get("test_results", []),
    }


def import_problem(problem: dict[str, Any], output_dir: Path, source: Path) -> dict[str, Any]:
    problem_id = str(problem["problem_id"])
    statement, input_desc, output_desc = split_platform_statement(str(problem.get("statement", "")))
    candidate = {
        "id": problem_id,
        "title": str(problem.get("title") or problem_id),
        "statement": statement,
        "input_desc": input_desc,
        "output_desc": output_desc,
        "signature": str(problem.get("signature", "")),
        "reference_solution": str(problem.get("reference_solution", "")),
        "public_tests": parse_cases(problem.get("public_tests", []), "p"),
        "hidden_tests": parse_cases(problem.get("author_tests", []), "a"),
        "target_weaknesses": infer_weaknesses(problem),
        "platform_seed": {
            "source_state": str(source),
            "platform_problem_id": problem_id,
            "platform_content_hash": problem.get("validation", {}).get("content_hash"),
            "platform_validation": problem.get("validation", {}).get("status"),
            "platform_statement": problem.get("statement", ""),
            "notes": problem.get("notes", ""),
            "failure_hypothesis": problem.get("failure_hypothesis", ""),
        },
    }
    validation = validate_problem(candidate, public_count=2, hidden_count=5, timeout=2.0)
    history = {
        "schema_version": "platform-seed-history.v1",
        "problem_id": problem_id,
        "source_state": str(source),
        "runs": [compact_run(run) for run in problem.get("run_records", []) if isinstance(run, dict)],
    }
    write_json(output_dir / f"{problem_id}.json", candidate)
    write_json(output_dir / f"{problem_id}.history.json", history)
    write_json(output_dir / f"{problem_id}.validation.json", validation)
    return {
        "problem_id": problem_id,
        "candidate_path": str(output_dir / f"{problem_id}.json"),
        "history_path": str(output_dir / f"{problem_id}.history.json"),
        "validation_path": str(output_dir / f"{problem_id}.validation.json"),
        "valid": validation["valid"],
        "weaknesses": candidate["target_weaknesses"],
        "historical_run_count": len(history["runs"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Import CodeSetArena problems into the platform seed corpus.")
    parser.add_argument("--state", required=True, help="Path to CodeSetArena student-state.json")
    parser.add_argument("--output-dir", default=str(ROOT / "platform_seeds"))
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    state_path = Path(args.state)
    output_dir = Path(args.output_dir)
    if output_dir.exists() and any(output_dir.iterdir()) and not args.overwrite:
        sys.stderr.write(f"output directory is not empty: {output_dir}; pass --overwrite\n")
        return 2
    if args.overwrite and output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    state = json.loads(state_path.read_text(encoding="utf-8"))
    imported = [import_problem(problem, output_dir, state_path) for problem in state.get("problems", []) if isinstance(problem, dict)]
    index = {"schema_version": "platform-seed-index.v1", "source_state": str(state_path), "problems": imported}
    write_json(output_dir / "index.json", index)
    sys.stdout.buffer.write((json.dumps(index, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
