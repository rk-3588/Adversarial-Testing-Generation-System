from __future__ import annotations

import argparse
import ast
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from extract_function import function_name_from_signature
from judge_problem import judge, load_problem


REQUIRED_FIELDS = {
    "id": str,
    "title": str,
    "statement": str,
    "signature": str,
    "reference_solution": str,
    "public_tests": list,
    "hidden_tests": list,
}

RECOMMENDED_FIELDS = {
    "input_desc": str,
    "output_desc": str,
}

OPTIONAL_LIST_FIELDS = {
    "target_weaknesses": "snake_case weakness tags",
    "coverage_requirements": "coverage requirement labels",
    "coverage_notes": "human-readable coverage notes",
}

TEST_ROLES = {"baseline", "attack", "control"}


@dataclass
class Issue:
    level: str
    code: str
    message: str


def add_error(issues: list[Issue], code: str, message: str) -> None:
    issues.append(Issue("error", code, message))


def add_warning(issues: list[Issue], code: str, message: str) -> None:
    issues.append(Issue("warning", code, message))


def jsonable(value: Any) -> bool:
    try:
        json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return False
    return True


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def signature_args(signature: str) -> tuple[str | None, set[str], str | None]:
    try:
        module = ast.parse(signature.rstrip() + "\n    pass\n")
        node = module.body[0]
    except Exception as exc:  # noqa: BLE001 - validator reports parser detail.
        return None, set(), f"cannot parse signature: {exc}"

    if not isinstance(node, ast.FunctionDef):
        return None, set(), "signature is not a function definition"

    if node.args.vararg or node.args.kwarg:
        return node.name, set(), "signature must not use *args or **kwargs"

    names = {arg.arg for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs}
    return node.name, names, None


def validate_shape(problem: dict[str, Any], issues: list[Issue], public_count: int, hidden_count: int) -> None:
    for field, expected_type in REQUIRED_FIELDS.items():
        if field not in problem:
            add_error(issues, "missing_field", f"missing required field: {field}")
            continue
        if not isinstance(problem[field], expected_type):
            add_error(
                issues,
                "bad_field_type",
                f"{field} must be {expected_type.__name__}, got {type(problem[field]).__name__}",
            )

    for field, expected_type in RECOMMENDED_FIELDS.items():
        if field not in problem:
            add_warning(issues, "missing_recommended_field", f"recommended field is missing: {field}")
        elif not isinstance(problem[field], expected_type):
            add_warning(
                issues,
                "bad_recommended_field_type",
                f"{field} should be {expected_type.__name__}, got {type(problem[field]).__name__}",
            )

    for text_field in ["id", "title", "statement", "signature", "reference_solution"]:
        value = problem.get(text_field)
        if isinstance(value, str) and not value.strip():
            add_error(issues, "empty_field", f"{text_field} must not be empty")

    if isinstance(problem.get("public_tests"), list) and len(problem["public_tests"]) != public_count:
        add_error(
            issues,
            "wrong_public_count",
            f"public_tests must contain exactly {public_count} cases, got {len(problem['public_tests'])}",
        )
    if isinstance(problem.get("hidden_tests"), list) and len(problem["hidden_tests"]) != hidden_count:
        add_error(
            issues,
            "wrong_hidden_count",
            f"hidden_tests must contain exactly {hidden_count} cases, got {len(problem['hidden_tests'])}",
        )

    forbidden = problem.get("forbidden")
    if forbidden is not None and (
        not isinstance(forbidden, list) or not all(isinstance(item, str) for item in forbidden)
    ):
        add_error(issues, "bad_forbidden", "forbidden must be a list[str] when present")

    for field, description in OPTIONAL_LIST_FIELDS.items():
        value = problem.get(field)
        if value is None:
            continue
        if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
            add_error(issues, f"bad_{field}", f"{field} must be a list of non-empty strings ({description})")
            continue
        if field == "target_weaknesses":
            bad_tags = [item for item in value if not item.replace("_", "").isalnum() or item.lower() != item]
            if bad_tags:
                add_error(
                    issues,
                    "bad_target_weakness_tag",
                    "target_weaknesses must use lowercase snake_case/alphanumeric tags: "
                    + ", ".join(bad_tags[:5]),
                )


def validate_signature(problem: dict[str, Any], issues: list[Issue]) -> set[str] | None:
    signature = problem.get("signature")
    if not isinstance(signature, str):
        return None

    try:
        function_name_from_signature(signature)
    except Exception as exc:  # noqa: BLE001 - validator reports parser detail.
        add_error(issues, "bad_signature", f"invalid function signature: {exc}")
        return None

    _name, args, error = signature_args(signature)
    if error:
        add_error(issues, "bad_signature", error)
        return None
    if not args:
        add_warning(issues, "empty_signature_args", "function signature has no explicit input arguments")
    return args


def validate_tests(problem: dict[str, Any], issues: list[Issue], arg_names: set[str] | None) -> None:
    seen_ids: set[str] = set()
    seen_kwargs: dict[str, tuple[str, Any]] = {}

    for group_name in ["public_tests", "hidden_tests"]:
        tests = problem.get(group_name)
        if not isinstance(tests, list):
            continue

        for index, test in enumerate(tests):
            prefix = f"{group_name}[{index}]"
            if not isinstance(test, dict):
                add_error(issues, "bad_test_type", f"{prefix} must be an object")
                continue

            test_id = test.get("id")
            if not isinstance(test_id, str) or not test_id.strip():
                add_error(issues, "bad_test_id", f"{prefix}.id must be a non-empty string")
            elif test_id in seen_ids:
                add_error(issues, "duplicate_test_id", f"duplicate test id: {test_id}")
            else:
                seen_ids.add(test_id)

            if "kwargs" not in test:
                add_error(issues, "missing_kwargs", f"{prefix}.kwargs is missing")
                continue
            kwargs = test["kwargs"]
            if not isinstance(kwargs, dict):
                add_error(issues, "bad_kwargs", f"{prefix}.kwargs must be an object")
                continue
            if arg_names is not None and set(kwargs) != arg_names:
                add_error(
                    issues,
                    "kwargs_signature_mismatch",
                    f"{prefix}.kwargs keys {sorted(kwargs)} do not match signature args {sorted(arg_names)}",
                )
            if not jsonable(kwargs):
                add_error(issues, "non_json_kwargs", f"{prefix}.kwargs must be JSON serializable")

            if "expected" not in test:
                add_error(issues, "missing_expected", f"{prefix}.expected is missing")
            elif not jsonable(test["expected"]):
                add_error(issues, "non_json_expected", f"{prefix}.expected must be JSON serializable")

            kwargs_key = canonical(kwargs) if jsonable(kwargs) else None
            if kwargs_key is not None and "expected" in test:
                expected_key = canonical(test["expected"]) if jsonable(test["expected"]) else None
                old = seen_kwargs.get(kwargs_key)
                if old and old[1] != expected_key:
                    add_error(
                        issues,
                        "conflicting_expected",
                        f"{prefix}.kwargs duplicates {old[0]} but has a different expected output",
                    )
                elif old:
                    add_warning(issues, "duplicate_kwargs", f"{prefix}.kwargs duplicates {old[0]}")
                else:
                    seen_kwargs[kwargs_key] = (prefix, expected_key)

    roles = problem.get("test_roles")
    if roles is None:
        return
    if not isinstance(roles, dict):
        add_error(issues, "bad_test_roles", "test_roles must be an object when present")
        return
    if set(roles) != seen_ids:
        add_error(issues, "test_roles_mismatch", "test_roles keys must exactly match all test ids")
        return
    pair_members: dict[str, list[tuple[str, str]]] = {}
    for test_id, descriptor in roles.items():
        if not isinstance(descriptor, dict):
            add_error(issues, "bad_test_role", f"test_roles.{test_id} must be an object")
            continue
        role = descriptor.get("role")
        if role not in TEST_ROLES:
            add_error(issues, "bad_test_role", f"test_roles.{test_id}.role must be one of {sorted(TEST_ROLES)}")
        pair_id = descriptor.get("pair_id")
        if pair_id is not None:
            if not isinstance(pair_id, str) or not pair_id.strip():
                add_error(issues, "bad_pair_id", f"test_roles.{test_id}.pair_id must be a non-empty string")
            else:
                pair_members.setdefault(pair_id, []).append((str(role), test_id))
        weaknesses = descriptor.get("weaknesses", [])
        if not isinstance(weaknesses, list) or not all(isinstance(tag, str) and tag.strip() for tag in weaknesses):
            add_error(issues, "bad_role_weaknesses", f"test_roles.{test_id}.weaknesses must be a list of strings")
    tests_by_id = {
        str(test.get("id")): test
        for group_name in ("public_tests", "hidden_tests")
        for test in problem.get(group_name, [])
        if isinstance(test, dict)
    }
    for pair_id, members in pair_members.items():
        member_roles = [role for role, _ in members]
        if sorted(member_roles) != ["attack", "control"]:
            add_error(issues, "unpaired_control", f"pair_id {pair_id} must contain one attack and one control role")
            continue
        attack_id = next(test_id for role, test_id in members if role == "attack")
        control_id = next(test_id for role, test_id in members if role == "control")
        attack = tests_by_id.get(attack_id)
        control = tests_by_id.get(control_id)
        if attack and control and canonical(attack.get("expected")) == canonical(control.get("expected")):
            add_error(
                issues,
                "indistinguishable_control_pair",
                f"pair_id {pair_id} has identical attack/control expected outputs",
            )


def validate_reference(problem: dict[str, Any], issues: list[Issue], timeout: float) -> dict[str, Any] | None:
    required_ok = all(field in problem and isinstance(problem[field], typ) for field, typ in REQUIRED_FIELDS.items())
    if not required_ok:
        return None

    report = judge(
        problem,
        problem["reference_solution"],
        timeout=timeout,
        check_forbidden=False,
        extract_answer=False,
    )
    if not report["passed"]:
        add_error(
            issues,
            "reference_failed",
            f"reference solution failed {report['summary'].get('passed', 0)}/{report['summary'].get('total', 0)} cases",
        )
    return report


def validate_problem(problem: dict[str, Any], public_count: int, hidden_count: int, timeout: float) -> dict[str, Any]:
    issues: list[Issue] = []
    validate_shape(problem, issues, public_count, hidden_count)
    arg_names = validate_signature(problem, issues)
    validate_tests(problem, issues, arg_names)
    reference_report = validate_reference(problem, issues, timeout)

    errors = [issue for issue in issues if issue.level == "error"]
    warnings = [issue for issue in issues if issue.level == "warning"]
    return {
        "problem_id": problem.get("id"),
        "valid": not errors,
        "summary": {
            "errors": len(errors),
            "warnings": len(warnings),
            "public_tests": len(problem.get("public_tests", [])) if isinstance(problem.get("public_tests"), list) else None,
            "hidden_tests": len(problem.get("hidden_tests", [])) if isinstance(problem.get("hidden_tests"), list) else None,
            "reference_passed": reference_report["passed"] if reference_report else None,
        },
        "issues": [issue.__dict__ for issue in issues],
        "reference_report": reference_report,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a candidate problem JSON before model evaluation.")
    parser.add_argument("problem", help="Path to problem JSON.")
    parser.add_argument("--public-count", type=int, default=2, help="Required number of public sample tests.")
    parser.add_argument("--hidden-count", type=int, default=5, help="Required number of hidden tests.")
    parser.add_argument("--timeout", type=float, default=2.0, help="Timeout per reference test case.")
    parser.add_argument("--json", action="store_true", help="Print compact JSON.")
    args = parser.parse_args()

    try:
        problem = load_problem(Path(args.problem))
    except Exception as exc:  # noqa: BLE001 - CLI reports load errors.
        report = {
            "problem_id": None,
            "valid": False,
            "summary": {"errors": 1, "warnings": 0, "reference_passed": None},
            "issues": [{"level": "error", "code": "load_failed", "message": str(exc)}],
            "reference_report": None,
        }
    else:
        report = validate_problem(problem, args.public_count, args.hidden_count, args.timeout)

    if args.json:
        output = json.dumps(report, ensure_ascii=False, separators=(",", ":"))
    else:
        output = json.dumps(report, ensure_ascii=False, indent=2)
    sys.stdout.buffer.write(output.encode("utf-8"))
    sys.stdout.buffer.write(b"\n")
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
