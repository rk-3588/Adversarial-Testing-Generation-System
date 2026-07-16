from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from env_config import load_env_file


ROOT = Path(__file__).resolve().parent.parent


def now_id() -> str:
    return time.strftime("%Y%m%d_%H%M%S")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    items = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_no}: invalid JSONL: {exc}") from exc
        if not isinstance(item, dict):
            raise ValueError(f"{path}:{line_no}: each idea must be an object")
        if not item.get("id") or not item.get("direction"):
            raise ValueError(f"{path}:{line_no}: idea requires id and direction")
        items.append(item)
    return items


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def append_jsonl(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"completed_valid_ideas": [], "attempted": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def run_generator(args: argparse.Namespace, idea: dict[str, Any]) -> tuple[dict[str, Any], str, str, float]:
    command = [
        sys.executable,
        str(ROOT / "tools" / "generate_candidates.py"),
        "--base-url",
        args.base_url,
        "--model",
        args.model,
        "--env-file",
        args.env_file,
        "--attempts",
        str(args.attempts),
        "--direction",
        idea["direction"],
        "--api-timeout",
        str(args.api_timeout),
        "--case-timeout",
        str(args.case_timeout),
        "--json",
    ]
    if args.no_json_mode:
        command.append("--no-json-mode")

    started = time.time()
    proc = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        timeout=args.process_timeout,
    )
    elapsed = time.time() - started
    stdout = proc.stdout.decode("utf-8", errors="replace")
    stderr = proc.stderr.decode("utf-8", errors="replace")
    try:
        result = json.loads(stdout)
    except json.JSONDecodeError:
        result = {"ok": False, "error": "generator returned non-JSON", "raw_stdout": stdout}
    result["returncode"] = proc.returncode
    result["command"] = command
    return result, stdout, stderr, elapsed


def copy_artifacts(run_dir: Path, result: dict[str, Any]) -> list[str]:
    copied = []
    for item in result.get("results", []):
        saved = item.get("saved_path")
        if not saved:
            continue
        src = Path(saved)
        if not src.exists():
            continue
        target_root = run_dir / ("candidates" if item.get("valid") else "rejects")
        target = target_root / src.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        copied.append(str(target))
    return copied


def summarize_result(result: dict[str, Any]) -> dict[str, Any]:
    attempts = result.get("results", [])
    valid = [item for item in attempts if item.get("valid")]
    rejected = [item for item in attempts if not item.get("valid")]
    rejection_previews = []
    for item in rejected[:3]:
        summary = item.get("summary")
        rejection_previews.append(
            {
                "attempt": item.get("attempt"),
                "problem_id": item.get("problem_id"),
                "summary": summary,
                "issues": item.get("issues", [])[:3],
                "expected_repair": item.get("expected_repair"),
                "error": item.get("error"),
            }
        )
    return {
        "ok": result.get("ok"),
        "attempts": len(attempts),
        "valid_count": len(valid),
        "valid_problem_ids": [item.get("problem_id") for item in valid],
        "rejected_count": len(rejected),
        "rejection_previews": rejection_previews,
        "error": result.get("error"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run long-lived idea-driven candidate generation.")
    parser.add_argument("--ideas", default=str(ROOT / "ideas" / "seed_ideas.jsonl"))
    parser.add_argument("--run-id", default=now_id())
    parser.add_argument("--base-url", default="https://www.niubiapi.com/v1")
    parser.add_argument("--model", default="gpt-5.5")
    parser.add_argument("--env-file", default=str(ROOT / ".env.generator"))
    parser.add_argument("--cycles", type=int, default=1, help="How many passes over the idea file.")
    parser.add_argument("--attempts", type=int, default=3, help="Generator repair attempts per idea.")
    parser.add_argument("--max-valid", type=int, default=0, help="Stop after N valid candidates; 0 means unlimited.")
    parser.add_argument("--sleep-sec", type=float, default=0.0)
    parser.add_argument("--api-timeout", type=float, default=300)
    parser.add_argument("--case-timeout", type=float, default=2)
    parser.add_argument("--process-timeout", type=float, default=600)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--no-json-mode", action="store_true")
    args = parser.parse_args()

    env_path = load_env_file(args.env_file)
    if args.env_file and env_path is None:
        raise RuntimeError(f"environment file not found: {args.env_file}")
    actual_base_url = os.environ.get("OPENAI_BASE_URL") or args.base_url

    ideas = read_jsonl(Path(args.ideas))
    run_dir = ROOT / "runs" / args.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = run_dir / "manifest.json"
    events_path = run_dir / "events.jsonl"
    state_path = run_dir / "state.json"

    if not manifest_path.exists():
        write_json(
            manifest_path,
            {
                "run_id": args.run_id,
                "created_at": now_id(),
                "ideas": str(Path(args.ideas)),
                "base_url": actual_base_url,
                "model": args.model,
                "cycles": args.cycles,
                "attempts": args.attempts,
            },
        )

    state = load_state(state_path) if args.resume else {"completed_valid_ideas": [], "attempted": {}}
    valid_total = 0

    for cycle in range(args.cycles):
        for idea in ideas:
            idea_id = idea["id"]
            if args.resume and idea_id in state.get("completed_valid_ideas", []):
                continue

            event: dict[str, Any] = {
                "time": now_id(),
                "cycle": cycle,
                "idea_id": idea_id,
                "tags": idea.get("tags", []),
                "direction": idea["direction"],
                "model": args.model,
                "base_url": actual_base_url,
            }
            started = time.time()
            try:
                result, stdout, stderr, elapsed = run_generator(args, idea)
                copied = copy_artifacts(run_dir, result)
                event.update(
                    {
                        "status": "ok" if result.get("ok") else "no_valid_candidate",
                        "elapsed_sec": round(elapsed, 3),
                        "summary": summarize_result(result),
                        "copied_artifacts": copied,
                        "stderr_preview": stderr[:1000],
                    }
                )
                if result.get("ok"):
                    valid_total += len([item for item in result.get("results", []) if item.get("valid")])
                    state.setdefault("completed_valid_ideas", []).append(idea_id)
            except Exception as exc:  # noqa: BLE001 - long runner records and continues.
                event.update(
                    {
                        "status": "runner_error",
                        "elapsed_sec": round(time.time() - started, 3),
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )

            state.setdefault("attempted", {}).setdefault(idea_id, 0)
            state["attempted"][idea_id] += 1
            append_jsonl(events_path, event)
            write_json(state_path, state)
            text = json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
            sys.stdout.buffer.write(text.encode("utf-8", errors="replace"))
            sys.stdout.buffer.flush()

            if args.max_valid and valid_total >= args.max_valid:
                return 0
            if args.sleep_sec > 0:
                time.sleep(args.sleep_sec)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
