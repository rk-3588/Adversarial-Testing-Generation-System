from __future__ import annotations

import argparse
import json
import subprocess
import sqlite3
import sys
from pathlib import Path
from typing import Any


def parse_json(value: str | None) -> Any:
    if not value:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


def provider_label(provider_json: str | None) -> str:
    data = parse_json(provider_json)
    if isinstance(data, dict):
        return data.get("label") or data.get("id") or "unknown"
    return "unknown"


def compact_grading(grading_json: str | None) -> dict[str, Any]:
    data = parse_json(grading_json)
    if not isinstance(data, dict):
        return {}
    return {
        "pass": data.get("pass"),
        "score": data.get("score"),
        "reason": data.get("reason"),
    }


def rejudge_output(output: str, problem_path: Path, timeout: float) -> dict[str, Any]:
    proc = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("judge_problem.py")),
            "--problem",
            str(problem_path),
            "--timeout",
            str(timeout),
            "--json",
        ],
        input=output.encode("utf-8", errors="replace"),
        capture_output=True,
    )
    if not proc.stdout:
        return {"passed": False, "error": proc.stderr.decode("utf-8", errors="replace")}
    report = json.loads(proc.stdout.decode("utf-8"))
    return {
        "passed": report.get("passed"),
        "summary": report.get("summary"),
        "uses_forbidden": report.get("uses_forbidden"),
        "bad_cases": [
            {
                "id": case.get("id"),
                "expected": case.get("expected"),
                "actual": case.get("actual"),
                "result": case.get("result"),
                "error_type": case.get("error_type"),
                "error": case.get("error"),
            }
            for case in report.get("cases", [])
            if case.get("result") != "passed"
        ],
    }


def iter_results(
    db_path: Path,
    eval_id: str | None,
    rejudge_problem: Path | None,
    timeout: float,
) -> list[dict[str, Any]]:
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    if eval_id:
        rows = con.execute(
            "select * from eval_results where eval_id = ? order by created_at, provider",
            (eval_id,),
        )
    else:
        rows = con.execute("select * from eval_results order by created_at, provider")

    results = []
    for row in rows:
        response = parse_json(row["response"])
        output = response.get("output") if isinstance(response, dict) else None
        item = {
            "eval_id": row["eval_id"],
            "provider": provider_label(row["provider"]),
            "success": bool(row["success"]),
            "score": row["score"],
            "latency_ms": row["latency_ms"],
            "error": row["error"],
            "grading": compact_grading(row["grading_result"]),
            "output_preview": output[:500] if isinstance(output, str) else None,
        }
        if rejudge_problem and isinstance(output, str):
            item["rejudge"] = rejudge_output(output, rejudge_problem, timeout)
        results.append(item)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Export promptfoo eval results as JSONL.")
    parser.add_argument("--db", default=".promptfoo/promptfoo.db", help="Path to promptfoo.db.")
    parser.add_argument("--eval-id", help="Only export one eval id.")
    parser.add_argument("--rejudge-problem", help="Problem JSON path for rejudging stored outputs.")
    parser.add_argument("--timeout", type=float, default=2.0, help="Per-case timeout for --rejudge-problem.")
    args = parser.parse_args()

    problem_path = Path(args.rejudge_problem) if args.rejudge_problem else None
    for item in iter_results(Path(args.db), args.eval_id, problem_path, args.timeout):
        sys.stdout.buffer.write(json.dumps(item, ensure_ascii=False).encode("utf-8"))
        sys.stdout.buffer.write(b"\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
