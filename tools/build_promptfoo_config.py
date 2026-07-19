from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import yaml

from model_config import (
    DEFAULT_SOLVER_MAX_TOKENS,
    FORMAL_SOLVER_REQUEST_TIMEOUT_MS,
    JUDGE_WALL_TIMEOUT_SECONDS,
    PLATFORM_COMPAT_MAX_TOKENS,
    solver_providers,
)


ROOT = Path(__file__).resolve().parent.parent

class LiteralString(str):
    """YAML literal block scalar (|). Use for multi-line content."""


def _literal_representer(dumper: yaml.Dumper, data: LiteralString) -> Any:
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")


yaml.add_representer(LiteralString, _literal_representer)


def _build_public_examples(public_tests: list[dict[str, Any]]) -> str:
    """Format public test cases as human-readable examples for the solve prompt."""
    lines = []
    for test in public_tests:
        kwargs_str = json.dumps(test.get("kwargs", {}), ensure_ascii=False, separators=(",", ":"))
        expected_str = json.dumps(test.get("expected"), ensure_ascii=False, separators=(",", ":"))
        lines.append(f"输入：{kwargs_str}")
        lines.append(f"输出：{expected_str}")
        lines.append("")
    return "\n".join(lines)


def _build_platform_public_examples(public_tests: list[dict[str, Any]]) -> str:
    """Match the official_func_zh_v6 public-example serialization exactly."""
    lines = []
    for test in public_tests:
        kwargs_str = json.dumps(test.get("kwargs", {}), ensure_ascii=False, separators=(",", ":"))
        expected_str = json.dumps(test.get("expected"), ensure_ascii=False, separators=(",", ":"))
        lines.append(f"输入：{kwargs_str}；输出：{expected_str}。")
    return "\n".join(lines)


def _platform_statement(problem: dict[str, Any]) -> str:
    return (
        str(problem.get("statement", "")).rstrip()
        + "\n\n输入："
        + str(problem.get("input_desc", ""))
        + "\n输出："
        + str(problem.get("output_desc", ""))
    )


def file_reference(path: Path, config_dir: Path) -> str:
    """Return a Promptfoo file:// path relative to the generated YAML file."""
    return "file://" + Path(os.path.relpath(path.resolve(), config_dir.resolve())).as_posix()


def problem_to_test(
    problem_path: Path,
    problem: dict[str, Any],
    platform_compatible: bool = True,
    config_dir: Path = ROOT,
) -> dict[str, Any]:
    """Build a single promptfoo test entry from a problem JSON."""
    problem_path = problem_path.resolve()
    rel_path = problem_path.relative_to(ROOT)

    return {
        "description": problem.get("id", problem_path.stem),
        "vars": (
            {
                "statement": LiteralString(_platform_statement(problem)),
                "public_examples": LiteralString(_build_platform_public_examples(problem.get("public_tests", []))),
                "signature": str(problem.get("signature", "")),
            }
            if platform_compatible
            else {
                "statement": LiteralString(str(problem.get("statement", "")).rstrip() + "\n"),
                "input_desc": str(problem.get("input_desc", "")),
                "output_desc": str(problem.get("output_desc", "")),
                "public_examples": LiteralString(_build_public_examples(problem.get("public_tests", []))),
                "signature": str(problem.get("signature", "")),
            }
        ),
        "assert": [
            {
                "type": "javascript",
                "value": file_reference(ROOT / "assertions" / "judge_code.js", config_dir),
                "config": {
                    "problemPath": rel_path.as_posix(),
                    "timeout": 2,
                    "wallTimeout": JUDGE_WALL_TIMEOUT_SECONDS,
                },
            }
        ],
    }


def build_config(
    problem_paths: list[Path],
    max_tokens: int | None = PLATFORM_COMPAT_MAX_TOKENS,
    request_timeout_ms: int = FORMAL_SOLVER_REQUEST_TIMEOUT_MS,
    provider_labels: set[str] | None = None,
    platform_compatible: bool = True,
    config_dir: Path = ROOT,
) -> dict[str, Any]:
    """Build the full promptfoo configuration as a Python dict."""
    tests = [
        problem_to_test(p, json.loads(p.read_text(encoding="utf-8")), platform_compatible, config_dir)
        for p in problem_paths
    ]

    providers = solver_providers(max_tokens, request_timeout_ms)
    if provider_labels is not None:
        providers = [provider for provider in providers if provider["label"] in provider_labels]
    return {
        "description": "Generated candidate evaluation (platform-compatible)" if platform_compatible else "Generated candidate evaluation (legacy)",
        "prompts": [
            file_reference(ROOT / "prompts" / ("solve_problem_platform.txt" if platform_compatible else "solve_problem.txt"), config_dir)
        ],
        "providers": providers,
        "tests": tests,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a promptfoo config from candidate problem JSON files.")
    parser.add_argument("--candidates-dir", default=str(ROOT / "candidates"))
    parser.add_argument("--output", default=str(ROOT / "promptfooconfig.generated.yaml"))
    parser.add_argument("--limit", type=int, help="Only include the first N candidates by filename.")
    parser.add_argument("--pattern", default="*.json", help="Glob pattern within candidates-dir.")
    parser.add_argument("--max-tokens", type=int, default=None, help="Maximum completion tokens per solver call. Omitted in platform-compatible mode.")
    parser.add_argument("--platform-compatible", action="store_true", default=True, help="Match CodeSetArena's official prompt and omit max_tokens (default).")
    parser.add_argument("--legacy-solver-profile", action="store_false", dest="platform_compatible", help="Use the former local prompt and explicit token cap.")
    parser.add_argument(
        "--request-timeout-ms",
        type=int,
        default=FORMAL_SOLVER_REQUEST_TIMEOUT_MS,
        help="Formal per-request solve budget; applied by run_promptfoo.ps1 for openai:chat.",
    )
    parser.add_argument("--providers", help="Comma-separated provider labels; defaults to all configured providers.")
    args = parser.parse_args()

    candidate_dir = Path(args.candidates_dir)
    paths = sorted(candidate_dir.glob(args.pattern))
    if args.limit is not None:
        paths = paths[: args.limit]
    if not paths:
        sys.stderr.write(f"no candidate JSON files found in {candidate_dir}\n")
        return 1

    if (args.max_tokens is not None and args.max_tokens <= 0) or args.request_timeout_ms <= 0:
        sys.stderr.write("--max-tokens, when set, and --request-timeout-ms must be positive\n")
        return 2
    output_path = Path(args.output)
    max_tokens = PLATFORM_COMPAT_MAX_TOKENS if args.platform_compatible else (args.max_tokens or DEFAULT_SOLVER_MAX_TOKENS)
    provider_labels = {item.strip() for item in (args.providers or "").split(",") if item.strip()} or None
    config = build_config(paths, max_tokens, args.request_timeout_ms, provider_labels, args.platform_compatible, output_path.parent)
    if not config["providers"]:
        sys.stderr.write("--providers did not match any configured provider labels\n")
        return 2

    with output_path.open("w", encoding="utf-8") as handle:
        yaml.dump(
            config,
            handle,
            allow_unicode=True,
            default_flow_style=False,
            sort_keys=False,
            indent=2,
            width=120,
        )
    sys.stdout.write(str(output_path) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
