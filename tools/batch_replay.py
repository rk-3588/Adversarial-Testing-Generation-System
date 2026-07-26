"""Batch replay CodeSetArena runs and collect failure patterns."""

from __future__ import annotations

import json, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from replay_platform_request import load_env, load_run, platform_problem, replay

STATE = Path(r"F:\.program\7.1.10\codesetarena-student-local-v7.1.10-linux-amd64\data\student-state.json")
OUT_DIR = Path(r"F:\.program\llm-problem-lab\runs\batch_replay")
OUT_DIR.mkdir(parents=True, exist_ok=True)

def main():
    load_env(Path(".env.solvers"))
    state = json.loads(STATE.read_text(encoding="utf-8"))

    # Collect all runs with Alibaba Cloud URLs, grouped by problem
    ali = "maas.aliyuncs.com"
    tasks = []
    for p in state.get("problems", []):
        for r in p.get("run_records", []):
            url = (r.get("api_request_raw") or {}).get("url", "")
            model = (r.get("api_request_raw") or {}).get("body", {}).get("model", "unknown")
            if ali in url:
                tasks.append((p["problem_id"], r["run_id"], model))

    print(f"Total tasks: {len(tasks)}")

    results = []
    for i, (pid, rid, model) in enumerate(tasks):
        out_path = OUT_DIR / f"{pid}__{rid}.json"
        if out_path.exists():
            # Already done
            try:
                prev = json.loads(out_path.read_text(encoding="utf-8"))
                if "error" not in prev:
                    results.append(prev)
                    continue
            except Exception:
                pass

        print(f"[{i+1}/{len(tasks)}] {pid[:12]}... {rid[:12]}... model={model}", end=" ", flush=True)
        try:
            problem, run = load_run(STATE, pid, rid)
            result = replay(problem, run, timeout=70)
            out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            results.append(result)
            judge = result.get("judge", {})
            passed = judge.get("passed", False)
            summary = judge.get("summary", {})
            fails = summary.get("failed", 0)
            print(f"-> {'PASS' if passed else f'FAIL({fails} wrong)'}")
        except Exception as exc:
            error_result = {"problem_id": pid, "run_id": rid, "model": model, "error": str(exc)}
            out_path.write_text(json.dumps(error_result, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"-> ERROR: {exc}")

    # Summarize
    print(f"\n{'='*60}")
    print(f"Completed: {len(results)} replays")
    failed = [r for r in results if not r.get("judge", {}).get("passed", False)]
    print(f"Failures: {len(failed)}")

    # Group by failure pattern
    for r in failed:
        judge = r.get("judge", {})
        bad_cases = [c for c in judge.get("cases", []) if c.get("result") != "passed"]
        print(f"\n--- {r.get('run_id')} model={r.get('model')} ---")
        for c in bad_cases:
            print(f"  {c.get('id')}: {c.get('result')} {c.get('reason','')} expected={json.dumps(c.get('expected'))} actual={json.dumps(c.get('actual'))}")

if __name__ == "__main__":
    main()
