from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml


ROOT = Path(__file__).resolve().parent.parent

SOLVE_WALL_TIMEOUT = 60  # seconds — models must finish solving within this limit

# Default models to evaluate against.
DEFAULT_PROVIDERS = [
    {
        "id": "openai:chat:deepseek-v4-flash",
        "label": "deepseek-v4-flash",
        "config": {
            "apiBaseUrl": "{{ env.OPENAI_BASE_URL }}",
            "apiKeyEnvar": "OPENAI_API_KEY",
            "temperature": 0,
            "top_p": 1.0,
            "max_tokens": 2048,
            "maxRetries": 1,
            "timeout": SOLVE_WALL_TIMEOUT * 1000,  # ms — API call timeout
        },
    },
    {
        "id": "openai:chat:qwen3.7-plus",
        "label": "qwen3.7-plus",
        "config": {
            "apiBaseUrl": "{{ env.OPENAI_BASE_URL }}",
            "apiKeyEnvar": "OPENAI_API_KEY",
            "temperature": 0,
            "top_p": 1.0,
            "max_tokens": 2048,
            "maxRetries": 1,
            "timeout": SOLVE_WALL_TIMEOUT * 1000,
        },
    },
    {
        "id": "openai:chat:qwen-coder-turbo",
        "label": "qwen-coder-turbo",
        "config": {
            "apiBaseUrl": "{{ env.OPENAI_BASE_URL }}",
            "apiKeyEnvar": "OPENAI_API_KEY",
            "temperature": 0,
            "top_p": 1.0,
            "max_tokens": 2048,
            "maxRetries": 1,
            "timeout": SOLVE_WALL_TIMEOUT * 1000,
        },
    },
    {
        "id": "openai:chat:glm-5.2",
        "label": "glm-5.2",
        "config": {
            "apiBaseUrl": "{{ env.OPENAI_BASE_URL }}",
            "apiKeyEnvar": "OPENAI_API_KEY",
            "temperature": 0,
            "top_p": 1.0,
            "max_tokens": 2048,
            "maxRetries": 1,
            "timeout": SOLVE_WALL_TIMEOUT * 1000,
        },
    },
    {
        "id": "openai:chat:kimi-k2.7-code",
        "label": "kimi-k2.7-code",
        "config": {
            "apiBaseUrl": "{{ env.OPENAI_BASE_URL }}",
            "apiKeyEnvar": "OPENAI_API_KEY",
            "temperature": 0,
            "top_p": 1.0,
            "max_tokens": 2048,
            "maxRetries": 1,
            "timeout": SOLVE_WALL_TIMEOUT * 1000,
        },
    },
]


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


def problem_to_test(problem_path: Path, problem: dict[str, Any]) -> dict[str, Any]:
    """Build a single promptfoo test entry from a problem JSON."""
    problem_path = problem_path.resolve()
    rel_path = problem_path.relative_to(ROOT)

    return {
        "description": problem.get("id", problem_path.stem),
        "vars": {
            "statement": LiteralString(str(problem.get("statement", "")).rstrip() + "\n"),
            "input_desc": str(problem.get("input_desc", "")),
            "output_desc": str(problem.get("output_desc", "")),
            "public_examples": LiteralString(_build_public_examples(problem.get("public_tests", []))),
            "signature": str(problem.get("signature", "")),
        },
        "assert": [
            {
                "type": "javascript",
                "value": "file://assertions/judge_code.js",
                "config": {
                    "problemPath": rel_path.as_posix(),
                    "timeout": 2,
                    "wallTimeout": SOLVE_WALL_TIMEOUT,
                },
            }
        ],
    }


def build_config(problem_paths: list[Path]) -> dict[str, Any]:
    """Build the full promptfoo configuration as a Python dict."""
    tests = [problem_to_test(p, json.loads(p.read_text(encoding="utf-8"))) for p in problem_paths]

    return {
        "description": "Generated candidate evaluation",
        "prompts": ["file://prompts/solve_problem.txt"],
        "providers": DEFAULT_PROVIDERS,
        "tests": tests,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a promptfoo config from candidate problem JSON files.")
    parser.add_argument("--candidates-dir", default=str(ROOT / "candidates"))
    parser.add_argument("--output", default=str(ROOT / "promptfooconfig.generated.yaml"))
    parser.add_argument("--limit", type=int, help="Only include the first N candidates by filename.")
    parser.add_argument("--pattern", default="*.json", help="Glob pattern within candidates-dir.")
    args = parser.parse_args()

    candidate_dir = Path(args.candidates_dir)
    paths = sorted(candidate_dir.glob(args.pattern))
    if args.limit is not None:
        paths = paths[: args.limit]
    if not paths:
        sys.stderr.write(f"no candidate JSON files found in {candidate_dir}\n")
        return 1

    config = build_config(paths)

    output_path = Path(args.output)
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
