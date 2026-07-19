from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from model_config import (
    DEFAULT_SOLVER_MAX_TOKENS,
    FORMAL_SOLVER_REQUEST_TIMEOUT_MS,
    STRONG_MODELS,
    TARGET_MODELS,
    model_csv,
)


ROOT = Path(__file__).resolve().parent.parent


def now_id() -> str:
    return time.strftime("%Y%m%d_%H%M%S")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def append_jsonl(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")


def run_command(command: list[str], timeout: float, cwd: Path = ROOT) -> dict[str, Any]:
    started = time.time()
    proc = subprocess.run(command, cwd=cwd, capture_output=True, timeout=timeout)
    elapsed = time.time() - started
    return {
        "command": command,
        "returncode": proc.returncode,
        "elapsed_sec": round(elapsed, 3),
        "stdout": proc.stdout.decode("utf-8", errors="replace"),
        "stderr": proc.stderr.decode("utf-8", errors="replace"),
    }


def extract_eval_id(stdout: str) -> str | None:
    # promptfoo prints both "Starting evaluation eval-..." and
    # "Eval complete (ID: eval-...)" depending on outcome.
    match = re.search(r"\b(eval-[A-Za-z0-9_-]+-\d{4}-\d{2}-\d{2}T[0-9:]+)", stdout)
    if match:
        return match.group(1)
    match = re.search(r"ID:\s*(eval-[^) \r\n]+)", stdout)
    return match.group(1) if match else None


def promptfoo_eval_succeeded(stdout: str, returncode: int, eval_id: str | None) -> bool:
    return returncode == 0 and eval_id is not None and "Eval complete" in stdout and "Eval aborted" not in stdout


def read_problem_id(problem_path: Path) -> str | None:
    try:
        data = json.loads(problem_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    return str(data.get("id") or problem_path.stem)


def count_run_candidates(run_dir: Path) -> int:
    candidates_dir = run_dir / "candidates"
    if not candidates_dir.exists():
        return 0
    return len(list(candidates_dir.glob("*.json")))


def export_finalists(
    run_dir: Path,
    analysis: dict[str, Any],
    min_attack_score: float,
    include_review_candidates: bool,
) -> list[str]:
    finalists = []
    for problem in analysis.get("problems", []):
        if problem.get("submission_ready"):
            finalists.append(problem)
        elif (
            include_review_candidates
            and problem.get("attack_score", 0.0) >= min_attack_score
            and not problem.get("broken_suspicion")
        ):
            finalists.append(problem)
    if not finalists:
        return []

    wanted = {str(p["problem"]) for p in finalists}
    source_dirs = [run_dir / "candidates", ROOT / "candidates", ROOT / "problems"]
    output_dir = run_dir / "finalists"
    output_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    seen_problem_ids: set[str] = set()

    for source_dir in source_dirs:
        if not source_dir.exists():
            continue
        for path in sorted(source_dir.glob("*.json")):
            problem_id = read_problem_id(path)
            if not problem_id or problem_id in seen_problem_ids:
                continue
            if problem_id not in wanted and path.stem not in wanted:
                continue
            target = output_dir / path.name
            shutil.copy2(path, target)
            copied.append(str(target))
            seen_problem_ids.add(problem_id)

    write_json(
        output_dir / "index.json",
        {
            "min_attack_score": min_attack_score,
            "include_review_candidates": include_review_candidates,
            "copied": copied,
            "finalists": finalists,
        },
    )
    return copied


def parse_json_stdout(result: dict[str, Any]) -> dict[str, Any] | None:
    try:
        return json.loads(result["stdout"])
    except json.JSONDecodeError:
        return None


def enrich_run_candidates(args: argparse.Namespace, run_dir: Path) -> dict[str, Any]:
    candidates_dir = run_dir / "candidates"
    paths = sorted(candidates_dir.glob("*.json")) if candidates_dir.exists() else []
    results = []
    ok_count = 0
    for path in paths:
        command = [
            sys.executable,
            str(ROOT / "tools" / "enrich_candidate_tests.py"),
            str(path),
            "--model",
            args.test_model,
            "--base-url",
            args.generator_base_url,
            "--env-file",
            args.generator_env_file,
            "--case-timeout",
            str(args.case_timeout),
            "--in-place",
            "--json",
        ]
        result = run_command(command, timeout=args.process_timeout)
        parsed = parse_json_stdout(result)
        item = {
            "path": str(path),
            "returncode": result["returncode"],
            "elapsed_sec": result["elapsed_sec"],
            "stdout_preview": result["stdout"][-1000:],
            "stderr_preview": result["stderr"][-1000:],
            "result": parsed,
        }
        if result["returncode"] == 0 and parsed and parsed.get("ok"):
            ok_count += 1
            item["enriched"] = True
        else:
            item["enriched"] = False
        results.append(item)
    return {
        "total": len(paths),
        "ok_count": ok_count,
        "failed_count": len(paths) - ok_count,
        "results": results,
    }


def quarantine_failed_enrichment(run_dir: Path, enrichment: dict[str, Any]) -> list[str]:
    """Keep unverified test rewrites out of the formal evaluation set."""
    quarantine_dir = run_dir / "rejects" / "enrichment_failed"
    moved: list[str] = []
    for item in enrichment.get("results", []):
        if item.get("enriched"):
            continue
        source = Path(str(item.get("path", "")))
        if not source.exists():
            continue
        quarantine_dir.mkdir(parents=True, exist_ok=True)
        target = quarantine_dir / source.name
        shutil.move(str(source), str(target))
        moved.append(str(target))
    return moved


def stage_event(run_dir: Path, stage: str, status: str, detail: dict[str, Any]) -> None:
    event = {
        "time": now_id(),
        "stage": stage,
        "status": status,
        **detail,
    }
    append_jsonl(run_dir / "events.jsonl", event)
    text = json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
    sys.stdout.buffer.write(text.encode("utf-8", errors="replace"))
    sys.stdout.buffer.flush()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the full generate -> eval -> analyze -> mutate loop.")
    parser.add_argument("--run-id", default=now_id())
    parser.add_argument("--ideas", default=str(ROOT / "ideas" / "seed_ideas.jsonl"))
    parser.add_argument("--generator-base-url", default="https://www.niubiapi.com/v1")
    parser.add_argument("--generator-model", default="gpt-5.5")
    parser.add_argument("--test-model", default="gpt-5.5", help="Model used by --enrich-tests to generate kwargs.")
    parser.add_argument("--generator-env-file", default=str(ROOT / ".env.generator"))
    parser.add_argument("--solver-env-file", default=str(ROOT / ".env.solvers"))
    parser.add_argument("--cycles", type=int, default=1)
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--max-valid", type=int, default=3)
    parser.add_argument("--eval", action="store_true", help="Run promptfoo after generation.")
    parser.add_argument("--eval-config", default="", help="Optional existing promptfoo config.")
    parser.add_argument("--eval-repeats", type=int, default=1, help="Repeat promptfoo eval N times for stability measurement.")
    parser.add_argument("--eval-timeout", type=float, default=1800)
    parser.add_argument("--no-cache-eval", action="store_true", help="Pass --no-cache to promptfoo eval.")
    parser.add_argument("--analyze", action="store_true", help="Analyze the promptfoo eval.")
    parser.add_argument("--mutate", action="store_true", help="Generate mutated ideas from analysis.")
    parser.add_argument("--export-finalists", action="store_true", help="Copy submission-ready candidate JSON files into the run directory.")
    parser.add_argument(
        "--export-review-candidates",
        action="store_true",
        help="With --export-finalists, also copy high-score non-broken candidates that are not submission_ready.",
    )
    parser.add_argument("--finalist-min-attack-score", type=float, default=0.5)
    parser.add_argument(
        "--target-models",
        default=model_csv(TARGET_MODELS),
    )
    parser.add_argument(
        "--strong-models",
        default=model_csv(STRONG_MODELS),
        help="Models whose wrong outputs control promotion and attack_score.",
    )
    parser.add_argument("--process-timeout", type=float, default=1200)
    parser.add_argument("--case-timeout", type=float, default=2.0)
    parser.add_argument("--solver-max-tokens", type=int, default=DEFAULT_SOLVER_MAX_TOKENS, help="Legacy-only completion-token cap for solver calls.")
    parser.add_argument("--platform-compatible", action="store_true", default=True, help="Match CodeSetArena's official prompt and omit max_tokens (default).")
    parser.add_argument("--legacy-solver-profile", action="store_false", dest="platform_compatible", help="Use the former local prompt and explicit completion-token cap.")
    parser.add_argument(
        "--solver-request-timeout-ms",
        type=int,
        default=FORMAL_SOLVER_REQUEST_TIMEOUT_MS,
        help="Hard end-to-end solver budget for formal Promptfoo evaluation.",
    )
    parser.add_argument(
        "--enrich-tests",
        action="store_true",
        default=True,
        help="Use a second model pass to replace tests with stronger kwargs (default).",
    )
    parser.add_argument(
        "--no-enrich-tests",
        action="store_false",
        dest="enrich_tests",
        help="Skip second-phase test generation; intended only for debugging.",
    )
    args = parser.parse_args()

    run_dir = ROOT / "runs" / args.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    write_json(
        run_dir / "manifest.json",
        {
            "run_id": args.run_id,
            "created_at": now_id(),
            "ideas": args.ideas,
            "generator_base_url": args.generator_base_url,
            "generator_model": args.generator_model,
            "test_model": args.test_model,
            "generator_env_file": args.generator_env_file,
            "solver_env_file": args.solver_env_file,
            "cycles": args.cycles,
            "attempts": args.attempts,
            "max_valid": args.max_valid,
            "target_models": args.target_models,
            "strong_models": args.strong_models,
            "eval_repeats": args.eval_repeats,
            "solver_max_tokens": args.solver_max_tokens,
            "platform_compatible": args.platform_compatible,
            "solver_request_timeout_ms": args.solver_request_timeout_ms,
        },
    )

    # 1. Generate valid candidates from ideas.
    generation_command = [
        sys.executable,
        str(ROOT / "tools" / "run_idea_loop.py"),
        "--run-id",
        args.run_id,
        "--ideas",
        args.ideas,
        "--base-url",
        args.generator_base_url,
        "--model",
        args.generator_model,
        "--env-file",
        args.generator_env_file,
        "--cycles",
        str(args.cycles),
        "--attempts",
        str(args.attempts),
        "--max-valid",
        str(args.max_valid),
        "--case-timeout",
        str(args.case_timeout),
    ]
    generation = run_command(generation_command, timeout=args.process_timeout)
    generated_count = count_run_candidates(run_dir)
    if generation["returncode"] != 0:
        generation_status = "failed"
    elif generated_count == 0:
        generation_status = "no_candidates"
    else:
        generation_status = "ok"
    stage_event(
        run_dir,
        "generate",
        generation_status,
        {
            "returncode": generation["returncode"],
            "elapsed_sec": generation["elapsed_sec"],
            "generated_count": generated_count,
            "stdout_preview": generation["stdout"][-2000:],
            "stderr_preview": generation["stderr"][-2000:],
        },
    )
    if generation["returncode"] != 0:
        return generation["returncode"]
    if generated_count == 0 and args.eval:
        return 2

    if args.enrich_tests and generated_count > 0:
        enrichment = enrich_run_candidates(args, run_dir)
        quarantined = quarantine_failed_enrichment(run_dir, enrichment)
        stage_event(
            run_dir,
            "enrich_tests",
            "ok" if enrichment["ok_count"] == enrichment["total"] else "partial_failed",
            {
                "total": enrichment["total"],
                "ok_count": enrichment["ok_count"],
                "failed_count": enrichment["failed_count"],
                "quarantined": quarantined,
                "results": enrichment["results"],
            },
        )
        if enrichment["ok_count"] == 0 and args.eval:
            return 3

    config_path: Path | None = Path(args.eval_config) if args.eval_config else None
    eval_ids: list[str] = []

    # 2. Build promptfoo config from this run's candidates.
    if args.eval and not config_path:
        candidates_dir = run_dir / "candidates"
        config_path = ROOT / f"promptfooconfig.{args.run_id}.yaml"
        config_copy_path = run_dir / "promptfooconfig.yaml"
        if not candidates_dir.exists() or not list(candidates_dir.glob("*.json")):
            stage_event(run_dir, "build_config", "skipped", {"reason": "no run candidates"})
            return 0
        build_command = [
                sys.executable,
                str(ROOT / "tools" / "build_promptfoo_config.py"),
                "--candidates-dir",
                str(candidates_dir),
                "--output",
                str(config_path),
                "--request-timeout-ms",
                str(args.solver_request_timeout_ms),
            ]
        if not args.platform_compatible:
            build_command.extend(["--legacy-solver-profile", "--max-tokens", str(args.solver_max_tokens)])
        build = run_command(
            build_command,
            timeout=120,
        )
        if build["returncode"] == 0 and config_path.exists():
            shutil.copy2(config_path, config_copy_path)
        stage_event(
            run_dir,
            "build_config",
            "ok" if build["returncode"] == 0 else "failed",
            {
                "returncode": build["returncode"],
                "config": str(config_path),
                "config_copy": str(config_copy_path),
                "stdout_preview": build["stdout"][-1000:],
                "stderr_preview": build["stderr"][-1000:],
            },
        )
        if build["returncode"] != 0:
            return build["returncode"]

    # 3. Run promptfoo.
    if args.eval and config_path:
        repeat_count = max(1, args.eval_repeats)
        for repeat_index in range(repeat_count):
            eval_result = run_command(
                [
                    "powershell",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(ROOT / "run_promptfoo.ps1"),
                    "-Config",
                    str(config_path),
                    "-EnvFile",
                    args.solver_env_file,
                    "-RequestTimeoutMs",
                    str(args.solver_request_timeout_ms),
                ]
                + (["--no-cache"] if args.no_cache_eval else []),
                timeout=args.eval_timeout,
            )
            eval_id = extract_eval_id(eval_result["stdout"])
            if eval_id:
                eval_ids.append(eval_id)
            eval_ok = promptfoo_eval_succeeded(eval_result["stdout"], eval_result["returncode"], eval_id)
            write_json(run_dir / f"promptfoo_result_{repeat_index + 1}.json", eval_result)
            stage_event(
                run_dir,
                "eval",
                "ok" if eval_ok else "failed",
                {
                    "repeat": repeat_index + 1,
                    "repeats": repeat_count,
                    "returncode": eval_result["returncode"],
                    "eval_id": eval_id,
                    "eval_ids": eval_ids,
                    "elapsed_sec": eval_result["elapsed_sec"],
                    "stdout_preview": eval_result["stdout"][-2000:],
                    "stderr_preview": eval_result["stderr"][-2000:],
                },
            )
            if not eval_ok:
                break
        write_json(run_dir / "eval_ids.json", {"eval_ids": eval_ids})

    # 4. Analyze promptfoo results.
    if args.analyze:
        if args.eval and not eval_ids:
            stage_event(
                run_dir,
                "analyze",
                "skipped",
                {"reason": "no eval ids from promptfoo; refusing to analyze historical database"},
            )
            return 1
        analyze_command = [
            sys.executable,
            str(ROOT / "tools" / "analyze_results.py"),
            "--json",
            "--target-models",
            args.target_models,
            "--strong-models",
            args.strong_models,
        ]
        if eval_ids:
            analyze_command.extend(["--eval-ids", ",".join(eval_ids)])
        analysis = run_command(analyze_command, timeout=120)
        parsed = parse_json_stdout(analysis)
        if parsed is not None:
            write_json(run_dir / "analysis.json", parsed)
            append_jsonl(run_dir / "analysis.jsonl", parsed)
        stage_event(
            run_dir,
            "analyze",
            "ok" if analysis["returncode"] == 0 else "failed",
            {
                "returncode": analysis["returncode"],
                "eval_ids": eval_ids,
                "analysis_path": str(run_dir / "analysis.json") if parsed is not None else None,
                "stdout_preview": analysis["stdout"][-2000:],
                "stderr_preview": analysis["stderr"][-1000:],
            },
        )
        if analysis["returncode"] != 0:
            return analysis["returncode"]
        if args.export_finalists and parsed is not None:
            copied = export_finalists(
                run_dir,
                parsed,
                args.finalist_min_attack_score,
                args.export_review_candidates,
            )
            stage_event(
                run_dir,
                "export_finalists",
                "ok",
                {
                    "count": len(copied),
                    "paths": copied,
                    "min_attack_score": args.finalist_min_attack_score,
                },
            )

    # 5. Mutate ideas from hard candidates.
    if args.mutate:
        mutated_path = run_dir / "mutated_ideas.jsonl"
        mutate_command = [
            sys.executable,
            str(ROOT / "tools" / "mutate_ideas.py"),
            "--output",
            str(mutated_path),
            "--target-models",
            args.target_models,
            "--strong-models",
            args.strong_models,
            "--env-file",
            args.generator_env_file,
        ]
        if eval_ids:
            mutate_command.extend(["--eval-ids", ",".join(eval_ids)])
        mutation = run_command(mutate_command, timeout=args.process_timeout)
        stage_event(
            run_dir,
            "mutate",
            "ok" if mutation["returncode"] == 0 else "failed",
            {
                "returncode": mutation["returncode"],
                "output": str(mutated_path),
                "stdout_preview": mutation["stdout"][-2000:],
                "stderr_preview": mutation["stderr"][-1000:],
            },
        )
        return mutation["returncode"]

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
