from __future__ import annotations

import argparse
import ast as ast_module
import importlib.util
import json
import multiprocessing as mp
import hashlib
import sys
import time
import traceback
from pathlib import Path
from typing import Any

from extract_function import extract_function, function_name_from_signature


def load_problem(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _value_digest(value: Any) -> str:
    """Return a compact, stable identifier for a JSON-compatible wrong answer."""
    try:
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        raw = repr(value)
    return hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()[:12]


def add_failure_signatures(report: dict[str, Any]) -> None:
    """Attach exact and shape-only signatures for downstream failure clustering."""
    exact: list[str] = []
    shape: list[str] = []
    failed_ids: list[str] = []
    for case in report["cases"]:
        if case.get("result") == "passed":
            continue
        case_id = str(case.get("id") or "unknown")
        failed_ids.append(case_id)
        kind = str(case.get("error_type") or case.get("reason") or case.get("result") or "error")
        shape.append(f"{case_id}:{kind}")
        if case.get("result") == "failed":
            exact.append(f"{case_id}:{kind}:{_value_digest(case.get('actual'))}")
        else:
            exact.append(f"{case_id}:{kind}")
    report["failure_signature"] = "|".join(sorted(exact))
    report["failure_shape"] = "|".join(sorted(shape))
    report["failed_case_ids"] = sorted(failed_ids)


def run_case(code: str, function_name: str, kwargs: dict[str, Any], timeout: float) -> dict[str, Any]:
    queue: mp.Queue = mp.Queue()
    proc = mp.Process(target=_worker, args=(code, function_name, kwargs, queue))
    proc.start()
    proc.join(timeout)
    if proc.is_alive():
        proc.terminate()
        proc.join(0.2)
        return {"status": "error", "error_type": "timeout", "error": f"exceeded {timeout}s"}
    if queue.empty():
        return {"status": "error", "error_type": "no_result", "error": "worker produced no result"}
    return queue.get()


def _worker(code: str, function_name: str, kwargs: dict[str, Any], queue: mp.Queue) -> None:
    namespace: dict[str, Any] = {}
    try:
        exec(code, namespace)
        func = namespace.get(function_name)
        if not callable(func):
            raise NameError(f"{function_name} is not defined")
        value = func(**kwargs)
        queue.put({"status": "ok", "value": value})
    except Exception as exc:  # noqa: BLE001 - report model-code failures verbatim.
        queue.put(
            {
                "status": "error",
                "error_type": type(exc).__name__,
                "error": repr(exc),
                "traceback": traceback.format_exc(limit=6),
            }
        )


def _parse_code_safe(code: str) -> ast_module.Module | None:
    """Try to parse code with ast; return None on failure."""
    try:
        return ast_module.parse(code)
    except SyntaxError:
        return None


def _attr_chain(node: ast_module.Attribute) -> str | None:
    """Reconstruct 'a.b.c' from nested Attribute nodes."""
    parts: list[str] = []
    current: ast_module.expr = node
    while isinstance(current, ast_module.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast_module.Name):
        parts.append(current.id)
        return ".".join(reversed(parts))
    return None


def _collect_ast_names(tree: ast_module.Module) -> tuple[set[str], set[str], set[str]]:
    """Walk AST and collect imported modules, bare call names, and dotted call chains."""
    imported_modules: set[str] = set()
    bare_calls: set[str] = set()
    dotted_calls: set[str] = set()

    for node in ast_module.walk(tree):
        if isinstance(node, ast_module.Import):
            for alias in node.names:
                imported_modules.add(alias.name)
        elif isinstance(node, ast_module.ImportFrom):
            if node.module:
                imported_modules.add(node.module)
        elif isinstance(node, ast_module.Call):
            if isinstance(node.func, ast_module.Name):
                bare_calls.add(node.func.id)
            elif isinstance(node.func, ast_module.Attribute):
                chain = _attr_chain(node.func)
                if chain:
                    dotted_calls.add(chain)

    return imported_modules, bare_calls, dotted_calls


def forbidden_hits(code: str, forbidden: list[str]) -> list[str]:
    """Detect forbidden patterns via AST analysis with string fallback.

    For each forbidden pattern the function:
    1. Parses the code with ``ast.parse`` and walks the tree.
    2. If the pattern looks like an import (``from X`` or ``import X``),
       checks whether module *X* appears in any ``Import`` or ``ImportFrom`` node.
    3. If the pattern looks like a function call (``func(``),
       checks ``Call`` nodes for bare names and dotted chains
       (e.g. ``float(x)`` → ``float``; ``builtins.float(x)`` → ``builtins.float``).
    4. Falls back to case-insensitive substring matching so that forbidden
       constructs inside comments, strings, or unparseable code are still caught.
    """
    hits: list[str] = []
    lowered_code = code.lower()
    tree = _parse_code_safe(code)

    imported_modules: set[str] = set()
    bare_calls: set[str] = set()
    dotted_calls: set[str] = set()

    if tree is not None:
        imported_modules, bare_calls, dotted_calls = _collect_ast_names(tree)

    for pattern in forbidden:
        pattern_lower = pattern.lower().strip()

        # --- import patterns: "from X" or "import X" ---
        if pattern_lower.startswith("from ") or pattern_lower.startswith("import "):
            module_name = pattern_lower.split(maxsplit=1)[1].strip()
            if module_name in imported_modules:
                hits.append(pattern)
                continue

        # --- function-call patterns: "func(" ---
        if pattern_lower.endswith("("):
            func_name = pattern_lower[:-1].strip()
            if func_name in bare_calls:
                hits.append(pattern)
                continue
            # Also catch dotted calls like decimal.Decimal / builtins.float
            if any(dc == func_name or dc.endswith("." + func_name) for dc in dotted_calls):
                hits.append(pattern)
                continue

        # --- string fallback ---
        if pattern_lower in lowered_code:
            if pattern not in hits:
                hits.append(pattern)

    return hits


def judge(
    problem: dict[str, Any],
    answer_text: str,
    timeout: float,
    check_forbidden: bool,
    extract_answer: bool = True,
    wall_timeout: float | None = None,
) -> dict[str, Any]:
    signature = problem["signature"]
    function_name = function_name_from_signature(signature)
    if extract_answer:
        extracted = extract_function(answer_text, signature)
        code = extracted.code
        extraction_error = extracted.error
    else:
        code = answer_text
        extraction_error = None

    report: dict[str, Any] = {
        "problem_id": problem.get("id"),
        "function_name": function_name,
        "valid_extraction": extraction_error is None,
        "extraction_error": extraction_error,
        "uses_forbidden": [],
        "passed": False,
        "summary": {},
        "cases": [],
        "wall_timeout_hit": False,
    }

    if check_forbidden:
        report["uses_forbidden"] = forbidden_hits(code, problem.get("forbidden", []))

    tests = []
    for test in problem.get("public_tests", []):
        tests.append(("public", test))
    for test in problem.get("hidden_tests", []):
        tests.append(("hidden", test))

    passed_count = 0
    started = time.time()

    for group, test in tests:
        # Check wall-timeout before running each case.
        elapsed = time.time() - started
        if wall_timeout is not None and elapsed >= wall_timeout:
            case_report = {
                "id": test.get("id"),
                "group": group,
                "kwargs": test["kwargs"],
                "expected": test["expected"],
                "result": "error",
                "error_type": "wall_timeout",
                "error": f"solve wall-timeout exceeded ({wall_timeout}s)",
            }
            report["cases"].append(case_report)
            report["wall_timeout_hit"] = True
            continue

        case_report: dict[str, Any] = {
            "id": test.get("id"),
            "group": group,
            "kwargs": test["kwargs"],
            "expected": test["expected"],
        }
        if extraction_error is not None:
            case_report.update({"result": "error", "error_type": "extraction_error", "error": extraction_error})
        else:
            # Use remaining wall-timeout as per-case cap so a single slow
            # case cannot blow past the overall deadline.
            remaining = None
            if wall_timeout is not None:
                remaining = wall_timeout - (time.time() - started)
                if remaining <= 0:
                    remaining = 0.1  # tiny grace to produce a clean timeout
            case_timeout = min(timeout, remaining) if remaining is not None else timeout

            outcome = run_case(code, function_name, test["kwargs"], case_timeout)
            if outcome["status"] == "ok":
                actual = outcome["value"]
                case_report["actual"] = actual
                if actual == test["expected"]:
                    case_report["result"] = "passed"
                    passed_count += 1
                else:
                    case_report["result"] = "failed"
                    case_report["reason"] = "wrong_output"
            else:
                case_report.update(
                    {
                        "result": "error",
                        "error_type": outcome.get("error_type"),
                        "error": outcome.get("error"),
                        "traceback": outcome.get("traceback"),
                    }
                )
        report["cases"].append(case_report)

    total = len(tests)
    report["summary"] = {
        "total": total,
        "passed": passed_count,
        "failed": sum(1 for case in report["cases"] if case["result"] == "failed"),
        "errors": sum(1 for case in report["cases"] if case["result"] == "error"),
        "duration_sec": round(time.time() - started, 4),
    }
    report["passed"] = (
        report["valid_extraction"]
        and passed_count == total
        and (not check_forbidden or not report["uses_forbidden"])
        and not report["wall_timeout_hit"]
    )
    add_failure_signatures(report)
    return report


def read_answer(args: argparse.Namespace, problem: dict[str, Any]) -> str:
    if args.reference:
        return problem["reference_solution"]
    if args.answer:
        return Path(args.answer).read_text(encoding="utf-8")
    return sys.stdin.buffer.read().decode("utf-8", errors="replace")


def main() -> int:
    parser = argparse.ArgumentParser(description="Judge a model answer against a local problem JSON.")
    parser.add_argument("--problem", required=True, help="Path to problem JSON.")
    parser.add_argument("--answer", help="Path to a model answer file. Reads stdin if omitted.")
    parser.add_argument("--reference", action="store_true", help="Judge the reference solution instead of a model answer.")
    parser.add_argument("--timeout", type=float, default=2.0, help="Timeout per test case in seconds.")
    parser.add_argument("--wall-timeout", type=float, default=None, help="Total solve wall-timeout in seconds. Exceeding this marks the attempt invalid.")
    parser.add_argument("--json", action="store_true", help="Print compact JSON only.")
    parser.add_argument(
        "--no-forbidden",
        action="store_true",
        help="Disable forbidden-pattern checks. Reference judging disables them by default.",
    )
    args = parser.parse_args()

    problem = load_problem(Path(args.problem))
    answer = read_answer(args, problem)
    check_forbidden = not args.no_forbidden and not args.reference
    report = judge(problem, answer, args.timeout, check_forbidden, extract_answer=not args.reference, wall_timeout=args.wall_timeout)

    if args.json:
        output = json.dumps(report, ensure_ascii=False, separators=(",", ":"))
    else:
        output = json.dumps(report, ensure_ascii=False, indent=2)
    sys.stdout.buffer.write(output.encode("utf-8"))
    sys.stdout.buffer.write(b"\n")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
