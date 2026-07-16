from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

from env_config import ROOT, load_env_file
from generate_candidates import (
    DEFAULT_BASE_URL,
    chat_completion,
    extract_json_object,
    read_text,
    repair_expected_from_reference,
    render_template,
    safe_id,
    write_json,
)
from validate_problem import validate_problem


def compact_tests(problem: dict[str, Any]) -> str:
    tests = {
        "public_tests": [
            {"id": t.get("id"), "kwargs": t.get("kwargs")}
            for t in problem.get("public_tests", [])
            if isinstance(t, dict)
        ],
        "hidden_tests": [
            {"id": t.get("id"), "kwargs": t.get("kwargs")}
            for t in problem.get("hidden_tests", [])
            if isinstance(t, dict)
        ],
    }
    return json.dumps(tests, ensure_ascii=False, indent=2)


def normalize_test_id(prefix: str, index: int, test: dict[str, Any]) -> str:
    raw = test.get("id")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return f"{prefix}-{index}"


def coerce_tests(
    generated: dict[str, Any],
    public_count: int,
    hidden_count: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    public_raw = generated.get("public_tests")
    hidden_raw = generated.get("hidden_tests")
    if not isinstance(public_raw, list) or not isinstance(hidden_raw, list):
        raise ValueError("test generator output must contain public_tests and hidden_tests lists")
    if len(public_raw) < public_count:
        raise ValueError(f"public_tests must contain at least {public_count} cases, got {len(public_raw)}")
    if len(hidden_raw) < hidden_count:
        raise ValueError(f"hidden_tests must contain at least {hidden_count} cases, got {len(hidden_raw)}")
    coercion_report = {
        "public_generated": len(public_raw),
        "hidden_generated": len(hidden_raw),
        "public_used": public_count,
        "hidden_used": hidden_count,
        "trimmed": max(0, len(public_raw) - public_count) + max(0, len(hidden_raw) - hidden_count),
    }
    public_raw = public_raw[:public_count]
    hidden_raw = hidden_raw[:hidden_count]

    def convert(group: str, items: list[Any]) -> list[dict[str, Any]]:
        converted = []
        for index, item in enumerate(items):
            if not isinstance(item, dict) or not isinstance(item.get("kwargs"), dict):
                raise ValueError(f"{group}[{index}] must be an object with kwargs")
            converted.append(
                {
                    "id": normalize_test_id("p" if group == "public_tests" else "a", index, item),
                    "kwargs": item["kwargs"],
                    "expected": None,
                }
            )
        return converted

    return convert("public_tests", public_raw), convert("hidden_tests", hidden_raw), coercion_report


def enrich_problem(problem: dict[str, Any], generated: dict[str, Any], args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Any]]:
    enriched = dict(problem)
    public_tests, hidden_tests, coercion_report = coerce_tests(generated, args.public_count, args.hidden_count)
    enriched["public_tests"] = public_tests
    enriched["hidden_tests"] = hidden_tests

    target_weaknesses = generated.get("target_weaknesses")
    if isinstance(target_weaknesses, list) and all(isinstance(item, str) for item in target_weaknesses):
        enriched["target_weaknesses"] = target_weaknesses
    elif isinstance(problem.get("target_weaknesses"), list):
        enriched["target_weaknesses"] = problem["target_weaknesses"]

    coverage_requirements = problem.get("coverage_requirements")
    if isinstance(coverage_requirements, list) and all(isinstance(item, str) for item in coverage_requirements):
        enriched["coverage_requirements"] = coverage_requirements

    coverage_notes = generated.get("coverage_notes")
    if isinstance(coverage_notes, list) and all(isinstance(item, str) for item in coverage_notes):
        enriched["coverage_notes"] = coverage_notes

    test_roles = generated.get("test_roles")
    if isinstance(test_roles, dict):
        enriched["test_roles"] = test_roles
    else:
        enriched.pop("test_roles", None)

    enriched, repair_report = repair_expected_from_reference(enriched, args.case_timeout)
    validation = validate_problem(enriched, args.public_count, args.hidden_count, args.case_timeout)
    meta = {
        "expected_repair": repair_report,
        "validation": validation,
        "coercion": coercion_report,
    }
    return enriched, meta


def output_path_for(problem: dict[str, Any], args: argparse.Namespace) -> Path:
    if args.output:
        return Path(args.output)
    if args.in_place:
        return Path(args.problem)
    base = safe_id(problem, f"enriched_{time.strftime('%Y%m%d_%H%M%S')}")
    return ROOT / "candidates" / f"{base}.enriched.json"


def reject_path_for(problem: dict[str, Any], args: argparse.Namespace) -> Path:
    base = safe_id(problem, f"enriched_reject_{time.strftime('%Y%m%d_%H%M%S')}")
    return ROOT / "rejects" / f"{base}.test_enrichment_reject.json"


def build_prompt(problem: dict[str, Any], args: argparse.Namespace) -> str:
    template = read_text(Path(args.prompt))
    values = {
        "statement": str(problem.get("statement", "")),
        "input_desc": str(problem.get("input_desc", "")),
        "output_desc": str(problem.get("output_desc", "")),
        "signature": str(problem.get("signature", "")),
        "reference_solution": str(problem.get("reference_solution", "")),
        "target_weaknesses": json.dumps(problem.get("target_weaknesses", []), ensure_ascii=False),
        "coverage_requirements": json.dumps(problem.get("coverage_requirements", []), ensure_ascii=False),
        "existing_tests": compact_tests(problem),
    }
    return render_template(template, values)


def run(args: argparse.Namespace) -> dict[str, Any]:
    env_path = load_env_file(args.env_file)
    if args.env_file and env_path is None:
        raise RuntimeError(f"environment file not found: {args.env_file}")
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key and not args.from_file:
        raise RuntimeError("OPENAI_API_KEY is not set. Set it in the environment file or process environment.")
    base_url = os.environ.get("OPENAI_BASE_URL") or args.base_url

    problem_path = Path(args.problem)
    problem = json.loads(problem_path.read_text(encoding="utf-8"))

    if args.from_file:
        raw_output = read_text(Path(args.from_file))
    else:
        raw_output = chat_completion(
            prompt=build_prompt(problem, args),
            model=args.model,
            base_url=base_url,
            api_key=api_key or "",
            temperature=args.temperature,
            top_p=args.top_p,
            max_tokens=args.max_tokens,
            timeout=args.api_timeout,
            json_mode=not args.no_json_mode,
        )

    generated = extract_json_object(raw_output)
    enriched: dict[str, Any] | None = None
    meta: dict[str, Any] | None = None
    valid = False
    error = None
    saved_path: Path
    try:
        enriched, meta = enrich_problem(problem, generated, args)
        valid = bool(meta["validation"]["valid"])
    except Exception as exc:  # noqa: BLE001 - preserve failed enrichment artifacts.
        error = f"{type(exc).__name__}: {exc}"

    if valid and enriched is not None:
        saved_path = output_path_for(enriched, args)
        write_json(saved_path, enriched)
    else:
        saved_path = reject_path_for(problem, args)
        write_json(
            saved_path,
            {
                "source_problem": str(problem_path),
                "raw_output": raw_output,
                "generated": generated,
                "enriched_problem": enriched,
                "meta": meta,
                "error": error,
            },
        )

    return {
        "ok": valid,
        "problem_id": (enriched or problem).get("id"),
        "source_path": str(problem_path),
        "saved_path": str(saved_path),
        "model": args.model,
        "base_url": base_url,
        "error": error,
        "summary": meta["validation"]["summary"] if meta else None,
        "issues": meta["validation"]["issues"][:5] if meta else [],
        "expected_repair": meta["expected_repair"] if meta else None,
        "coercion": meta.get("coercion") if meta else None,
        "target_weaknesses": (enriched or {}).get("target_weaknesses") if enriched else generated.get("target_weaknesses"),
        "coverage_notes": (enriched or {}).get("coverage_notes") if enriched else generated.get("coverage_notes"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate stronger kwargs tests for an existing valid candidate.")
    parser.add_argument("problem", help="Candidate problem JSON path.")
    parser.add_argument("--model", default="gpt-5.5", help="Test-case generator model name.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--env-file", default=str(ROOT / ".env.generator"))
    parser.add_argument("--prompt", default=str(ROOT / "prompts" / "generate_test_cases.txt"))
    parser.add_argument("--output", help="Output path for the enriched candidate.")
    parser.add_argument("--in-place", action="store_true", help="Overwrite the source problem only if enrichment validates.")
    parser.add_argument("--temperature", type=float, default=0.8)
    parser.add_argument("--top-p", type=float, default=0.95)
    parser.add_argument("--max-tokens", type=int, default=3072)
    parser.add_argument("--api-timeout", type=float, default=300)
    parser.add_argument("--case-timeout", type=float, default=2.0)
    parser.add_argument("--public-count", type=int, default=2)
    parser.add_argument("--hidden-count", type=int, default=5)
    parser.add_argument("--no-json-mode", action="store_true")
    parser.add_argument("--from-file", help="Read raw test-generator output from a file instead of calling an API.")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    try:
        result = run(args)
    except Exception as exc:  # noqa: BLE001 - CLI reports operational failures.
        result = {
            "ok": False,
            "problem_id": None,
            "source_path": args.problem,
            "saved_path": None,
            "model": args.model,
            "base_url": os.environ.get("OPENAI_BASE_URL") or args.base_url,
            "error": f"{type(exc).__name__}: {exc}",
        }

    text = json.dumps(result, ensure_ascii=False, separators=(",", ":") if args.json else None, indent=None if args.json else 2)
    sys.stdout.buffer.write(text.encode("utf-8"))
    sys.stdout.buffer.write(b"\n")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
