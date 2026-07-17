from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TARGET_MODELS = [
    "deepseek-v4-flash",
    "qwen3.7-plus",
    "qwen-coder-turbo",
    "glm-5.2",
    "kimi-k2.7-code",
]

# Promotion is based on this explicitly curated, stronger cohort. Other
# configured models remain useful comparison data, not promotion evidence.
DEFAULT_STRONG_MODELS = [
    "deepseek-v4-flash",
    "qwen3.7-plus",
    "kimi-k2.7-code",
]


def _candidate_metadata_paths() -> list[Path]:
    paths: list[Path] = []
    runs_dir = ROOT / "runs"
    if runs_dir.exists():
        paths.extend(sorted(runs_dir.glob("*/candidates/*.json")))
        paths.extend(sorted(runs_dir.glob("*/finalists/*.json")))
    for folder in [ROOT / "candidates", ROOT / "problems"]:
        if folder.exists():
            paths.extend(sorted(folder.glob("*.json")))
    return paths


def load_problem_metadata() -> dict[str, dict[str, Any]]:
    metadata: dict[str, dict[str, Any]] = {}
    for path in _candidate_metadata_paths():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        problem_id = str(data.get("id") or path.stem)
        candidate = {
            "path": str(path),
            "target_weaknesses": data.get("target_weaknesses", []),
            "coverage_requirements": data.get("coverage_requirements", []),
            "coverage_notes": data.get("coverage_notes", []),
            "test_roles": data.get("test_roles", {}),
        }
        existing = metadata.get(problem_id)
        # Enriched candidates carry experiment roles. Prefer them over an
        # un-enriched root copy with the same id, then prefer the newest file.
        if existing is None:
            metadata[problem_id] = candidate
            continue
        existing_has_roles = isinstance(existing.get("test_roles"), dict) and bool(existing["test_roles"])
        candidate_has_roles = isinstance(candidate.get("test_roles"), dict) and bool(candidate["test_roles"])
        if candidate_has_roles and not existing_has_roles:
            metadata[problem_id] = candidate
        elif candidate_has_roles == existing_has_roles:
            try:
                if path.stat().st_mtime >= Path(existing["path"]).stat().st_mtime:
                    metadata[problem_id] = candidate
            except OSError:
                metadata[problem_id] = candidate
    return metadata


def summarize_weaknesses(problems: list[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[str, dict[str, Any]] = {}
    for problem in problems:
        for tag in problem.get("target_weaknesses", []):
            if not isinstance(tag, str) or not tag:
                continue
            bucket = buckets.setdefault(
                tag,
                {
                    "tag": tag,
                    "problem_count": 0,
                    "submission_ready_count": 0,
                    "avg_attack_score": 0.0,
                    "avg_semantic_failure_weight": 0.0,
                    "problems": [],
                },
            )
            bucket["problem_count"] += 1
            bucket["submission_ready_count"] += 1 if problem.get("submission_ready") else 0
            bucket["avg_attack_score"] += float(problem.get("attack_score", 0.0))
            bucket["avg_semantic_failure_weight"] += float(problem.get("semantic_failure_weight", 0.0))
            bucket["problems"].append(problem.get("problem"))

    rows = []
    for bucket in buckets.values():
        count = bucket["problem_count"] or 1
        bucket["avg_attack_score"] = round(bucket["avg_attack_score"] / count, 4)
        bucket["avg_semantic_failure_weight"] = round(bucket["avg_semantic_failure_weight"] / count, 4)
        rows.append(bucket)
    rows.sort(key=lambda row: (-row["avg_attack_score"], -row["problem_count"], row["tag"]))
    return rows


def parse_json(value: str | None) -> Any:
    """Parse a JSON string, returning None on failure rather than raising."""
    if not value:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


def provider_label(provider_json: str | None) -> str:
    """Extract a human-readable provider label from the stored JSON."""
    data = parse_json(provider_json)
    if isinstance(data, dict):
        return data.get("label") or data.get("id") or "unknown"
    return str(data or "unknown")


def problem_name(test_case_json: str | None) -> str:
    """Extract the problem identifier from the stored test_case JSON."""
    data = parse_json(test_case_json)
    if isinstance(data, dict):
        return str(data.get("description") or "unknown")
    return "unknown"


def compact_grading(grading_json: str | None) -> dict[str, Any]:
    """Extract key fields from the custom grading_result JSON."""
    data = parse_json(grading_json)
    if not isinstance(data, dict):
        return {}
    return {
        "pass": data.get("pass"),
        "score": data.get("score"),
        "reason": data.get("reason"),
    }


def judge_fingerprint(reason: str | None) -> dict[str, Any]:
    """Read the compact per-case result emitted by assertions/judge_code.js."""
    if not reason:
        return {}
    marker = "[judge-fingerprint:"
    start = reason.rfind(marker)
    if start < 0:
        return {}
    payload = reason[start + len(marker):].rstrip()
    if not payload.endswith("]"):
        return {}
    try:
        value = json.loads(payload[:-1])
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def failure_consistency(providers: list[dict[str, Any]]) -> dict[str, Any]:
    """Cluster wrong answers by failed-case shape and exact observed output."""
    failed = [p for p in providers if not p["success"] and p.get("failure_type") == "wrong_output"]
    if not failed:
        return {"count": 0, "shape_consistency": 0.0, "exact_consistency": 0.0, "dominant_shape": None, "dominant_exact": None}
    shapes = Counter(p.get("failure_shape") or "unavailable" for p in failed)
    exacts = Counter(p.get("failure_signature") or "unavailable" for p in failed)
    dominant_shape, shape_count = shapes.most_common(1)[0]
    dominant_exact, exact_count = exacts.most_common(1)[0]
    return {
        "count": len(failed),
        "shape_consistency": round(shape_count / len(failed), 4),
        "exact_consistency": round(exact_count / len(failed), 4),
        "dominant_shape": dominant_shape,
        "dominant_exact": dominant_exact,
    }


def control_experiment(providers: list[dict[str, Any]], test_roles: Any) -> dict[str, Any] | None:
    """Measure whether declared attack tests fail more often than controls."""
    if not isinstance(test_roles, dict):
        return None
    attack_ids = {test_id for test_id, meta in test_roles.items() if isinstance(meta, dict) and meta.get("role") == "attack"}
    control_ids = {test_id for test_id, meta in test_roles.items() if isinstance(meta, dict) and meta.get("role") == "control"}
    if not attack_ids or not control_ids:
        return None
    attack_trials = control_trials = attack_failures = control_failures = 0
    for provider in providers:
        # A formatting/execution failure says nothing about the claimed
        # semantic weakness, so exclude that model from the paired trial.
        if provider.get("failure_type") not in {"passed", "wrong_output"}:
            continue
        failed_ids = set(provider.get("failed_case_ids") or [])
        attack_trials += len(attack_ids)
        control_trials += len(control_ids)
        attack_failures += len(attack_ids & failed_ids)
        control_failures += len(control_ids & failed_ids)
    if not attack_trials or not control_trials:
        return None
    attack_rate = attack_failures / attack_trials
    control_rate = control_failures / control_trials
    return {
        "attack_case_count": len(attack_ids),
        "control_case_count": len(control_ids),
        "attack_failure_rate": round(attack_rate, 4),
        "control_failure_rate": round(control_rate, 4),
        "delta": round(attack_rate - control_rate, 4),
        "hypothesis_supported": control_rate <= 0.30 and attack_rate >= control_rate + 0.20,
    }


def classify_failure(reason: str | None, success: bool) -> str:
    """Classify a model result for adversarial analysis."""
    if success:
        return "passed"
    if not reason:
        return "infrastructure_error"
    text = (reason or "").lower()
    if "failed 0/0" in text:
        return "infrastructure_error"
    if "401" in text or "unauthorized" in text or "api-key" in text or "api key" in text:
        return "infrastructure_error"
    if "forbidden" in text:
        return "forbidden"
    if "extraction_error" in text or "could not extract" in text:
        return "extraction_error"
    if "wall-timeout" in text or "timed out" in text:
        return "wall_timeout"
    if "timeout" in text:
        return "case_timeout"
    runtime_markers = (
        "traceback",
        "exception",
        "nameerror",
        "keyerror",
        "typeerror",
        "valueerror",
        "attributeerror",
        "indexerror",
        "syntaxerror",
        "runtimeerror",
    )
    if any(marker in text for marker in runtime_markers):
        return "runtime_error"
    if "expected" in text and ("got" in text or "actual" in text):
        return "wrong_output"
    if "failed " in text and "/" in text:
        return "wrong_output"
    if "error" in text:
        return "runtime_error"
    return "unknown"


def is_target_model(label: str, target_models: list[str]) -> bool:
    lowered = label.lower()
    return any(target.lower() in lowered for target in target_models)


def consistency_score(providers: list[dict[str, Any]]) -> float:
    """Estimate repeated-run stability from same problem/model outcomes.

    If each model only appeared once, stability is unknown but treated as 1.0
    rather than penalized. Once repeated evals exist, disagreement lowers score.
    """
    by_model: dict[str, list[bool]] = {}
    for provider in providers:
        by_model.setdefault(provider["label"], []).append(bool(provider["success"]))

    scores = []
    for outcomes in by_model.values():
        if len(outcomes) <= 1:
            scores.append(1.0)
            continue
        counts = Counter(outcomes)
        scores.append(max(counts.values()) / len(outcomes))
    if not scores:
        return 0.0
    return sum(scores) / len(scores)


def semantic_failure_weight(providers: list[dict[str, Any]]) -> float:
    """Prefer deterministic wrong-output failures over extraction/timeouts/forbidden."""
    failed = [
        p
        for p in providers
        if not p["success"] and p.get("failure_type") != "infrastructure_error"
    ]
    if not failed:
        return 0.0
    good_failure_kinds = {"wrong_output"}
    good = sum(1 for p in failed if p.get("failure_type") in good_failure_kinds)
    return good / len(failed)


def analyze(
    db_path: Path,
    eval_id: str | None = None,
    eval_ids: list[str] | None = None,
    min_results: int = 1,
    target_models: list[str] | None = None,
    strong_models: list[str] | None = None,
) -> dict[str, Any]:
    """Read promptfoo eval results and rank problems by adversarial strength.

    The goal is to find problems that defeat models — the higher the fail
    rate, the better the problem for submission.  Discrimination (variance
    across models) is recorded but secondary.

    Parameters
    ----------
    db_path : Path
        Path to ``promptfoo.db``.
    eval_id : str | None
        If set, only analyze results from this evaluation run.
    eval_ids : list[str] | None
        If set, only analyze results from these evaluation runs.
    min_results : int
        Skip problems with fewer than this many provider results.

    Returns
    -------
    dict
        A report ranked by fail_rate (hardest first).
    """
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row

    selected_eval_ids = eval_ids or ([eval_id] if eval_id else [])

    if selected_eval_ids:
        placeholders = ",".join("?" for _ in selected_eval_ids)
        rows = con.execute(
            f"SELECT * FROM eval_results WHERE eval_id IN ({placeholders}) ORDER BY eval_id, test_idx, provider",
            selected_eval_ids,
        ).fetchall()
    else:
        rows = con.execute(
            "SELECT * FROM eval_results ORDER BY created_at, test_idx, provider",
        ).fetchall()

    con.close()

    target_models = target_models or DEFAULT_TARGET_MODELS
    strong_models = strong_models or DEFAULT_STRONG_MODELS
    metadata_by_problem = load_problem_metadata()

    # ── Group by problem ──────────────────────────────────────────────
    problems: dict[str, dict[str, Any]] = {}
    seen_evals: set[str] = set()

    for row in rows:
        name = problem_name(row["test_case"])
        label = provider_label(row["provider"])
        grading = compact_grading(row["grading_result"])
        eval_id_val = row["eval_id"]

        seen_evals.add(eval_id_val)

        if name not in problems:
            problems[name] = {
                "problem": name,
                "eval_ids": [],
                "providers": [],
            }

        entry = problems[name]
        if eval_id_val not in entry["eval_ids"]:
            entry["eval_ids"].append(eval_id_val)

        success = bool(row["success"])
        reason = grading.get("reason")
        failure_type = classify_failure(reason, success)
        fingerprint = judge_fingerprint(reason)

        entry["providers"].append(
            {
                "label": label,
                "success": success,
                "score": row["score"],
                "grading_pass": grading.get("pass"),
                "grading_score": grading.get("score"),
                "reason": reason,
                "failure_type": failure_type,
                "eval_id": eval_id_val,
                "failure_signature": fingerprint.get("exact"),
                "failure_shape": fingerprint.get("shape"),
                "failed_case_ids": fingerprint.get("failed", []),
            }
        )

    # ── Compute per-problem metrics ───────────────────────────────────
    # Adversarial framing: the primary metric is fail_rate.
    # Problems that defeat more models are ranked higher.
    # Discrimination (variance) is kept as a secondary signal — low
    # variance + high fail_rate means the problem is *consistently* hard.
    ranked = []

    for name, data in problems.items():
        providers = data["providers"]
        n = len(providers)
        if n < min_results:
            continue

        effective_providers = [
            p for p in providers if p.get("failure_type") != "infrastructure_error"
        ]
        effective_n = len(effective_providers)
        pass_count = sum(1 for p in effective_providers if p["success"])
        fail_count = effective_n - pass_count
        fail_rate = fail_count / effective_n if effective_n else 0.0
        failure_types = Counter(p["failure_type"] for p in providers)

        # Per-model fail rates (for consistency check)
        model_outcomes: dict[str, list[bool]] = {}
        for pv in providers:
            model_outcomes.setdefault(pv["label"], []).append(pv["success"])
        unique_models = list(model_outcomes)
        target_providers = [
            p
            for p in effective_providers
            if is_target_model(p["label"], target_models)
        ]
        strong_providers = [
            p
            for p in effective_providers
            if is_target_model(p["label"], strong_models)
        ]
        weak_providers = [
            p
            for p in effective_providers
            if not is_target_model(p["label"], target_models)
        ]
        target_fail_count = sum(1 for p in target_providers if not p["success"])
        target_wrong_output_count = sum(1 for p in target_providers if p.get("failure_type") == "wrong_output")
        strong_fail_count = sum(1 for p in strong_providers if not p["success"])
        strong_wrong_output_count = sum(1 for p in strong_providers if p.get("failure_type") == "wrong_output")
        weak_fail_count = sum(1 for p in weak_providers if not p["success"])
        target_fail_rate = target_fail_count / len(target_providers) if target_providers else 0.0
        target_wrong_output_rate = target_wrong_output_count / len(target_providers) if target_providers else 0.0
        strong_fail_rate = strong_fail_count / len(strong_providers) if strong_providers else 0.0
        strong_wrong_output_rate = strong_wrong_output_count / len(strong_providers) if strong_providers else 0.0
        weak_fail_rate = weak_fail_count / len(weak_providers) if weak_providers else 0.0
        stability = consistency_score(effective_providers)
        strong_stability = consistency_score(strong_providers)
        semantic_weight = semantic_failure_weight(effective_providers)
        strong_semantic_weight = semantic_failure_weight(strong_providers)
        attack_score = round(strong_wrong_output_rate * strong_stability * (0.5 + 0.5 * strong_semantic_weight), 4)
        experiment = control_experiment(strong_providers, metadata_by_problem.get(name, {}).get("test_roles"))
        clusters = failure_consistency(strong_providers)
        if experiment is not None and not experiment["hypothesis_supported"]:
            # A declared attack/control pair that does not separate the two
            # conditions is evidence against the claimed weakness, not a win.
            attack_score = 0.0
        broken_suspicion = (
            fail_rate == 1.0
            and failure_types.get("wrong_output", 0) == 0
            and fail_count > 0
        )

        # Submission readiness is target-model oriented: a weak OCR-only
        # failure should not rank as a strong candidate.
        submission_ready = (
            len(strong_providers) >= min(2, len(strong_models))
            and strong_wrong_output_rate >= 0.5
            and strong_wrong_output_count >= min(2, len(strong_providers))
            and strong_stability >= 0.95
            and strong_semantic_weight >= 0.5
            and (experiment is None or experiment["hypothesis_supported"])
            and not broken_suspicion
        )

        ranked.append(
            {
                "problem": name,
                "metadata_path": metadata_by_problem.get(name, {}).get("path"),
                "target_weaknesses": metadata_by_problem.get(name, {}).get("target_weaknesses", []),
                "coverage_requirements": metadata_by_problem.get(name, {}).get("coverage_requirements", []),
                "coverage_notes": metadata_by_problem.get(name, {}).get("coverage_notes", []),
                "num_evals": len(data["eval_ids"]),
                "num_providers": n,
                "effective_provider_count": effective_n,
                "unique_models": len(unique_models),
                "pass_count": pass_count,
                "fail_count": fail_count,
                "fail_rate": round(fail_rate, 4),
                "target_models": target_models,
                "target_provider_count": len(target_providers),
                "target_fail_count": target_fail_count,
                "target_fail_rate": round(target_fail_rate, 4),
                "target_wrong_output_count": target_wrong_output_count,
                "target_wrong_output_rate": round(target_wrong_output_rate, 4),
                "strong_models": strong_models,
                "strong_provider_count": len(strong_providers),
                "strong_fail_count": strong_fail_count,
                "strong_fail_rate": round(strong_fail_rate, 4),
                "strong_wrong_output_count": strong_wrong_output_count,
                "strong_wrong_output_rate": round(strong_wrong_output_rate, 4),
                "weak_provider_count": len(weak_providers),
                "weak_fail_count": weak_fail_count,
                "weak_fail_rate": round(weak_fail_rate, 4),
                "stability_score": round(stability, 4),
                "semantic_failure_weight": round(semantic_weight, 4),
                "attack_score": attack_score,
                "broken_suspicion": broken_suspicion,
                "failure_types": dict(failure_types),
                "failure_clusters": clusters,
                "control_experiment": experiment,
                "submission_ready": submission_ready,
                "eval_ids": data["eval_ids"],
                "providers": providers,
            }
        )

    # Primary sort: attack_score, then target fail rate, then overall fail rate.
    ranked.sort(
        key=lambda p: (
            -p["attack_score"],
            -p["target_fail_rate"],
            -p["fail_rate"],
            p["problem"],
        )
    )

    submission_count = sum(1 for p in ranked if p["submission_ready"])

    return {
        "eval_ids": sorted(seen_evals),
        "total_problems": len(ranked),
        "submission_ready_count": submission_count,
        "total_provider_labels": len(
            {p["label"] for r in ranked for p in r["providers"]}
        ),
        "target_models": target_models,
        "strong_models": strong_models,
        "weakness_summary": summarize_weaknesses(ranked),
        "problems": ranked,
    }


def _print_table(report: dict[str, Any]) -> None:
    """Print a human-readable ranking table to stdout."""
    problems = report.get("problems", [])
    if not problems:
        print("No problems found in the database.")
        return

    header = (
        f"{'Problem':<36} {'Evals':>5} {'Models':>7} {'Fail%':>7} "
        f"{'TFail%':>7} {'SWrong%':>8} {'Stable':>7} {'Sem':>5} {'Atk':>6} {'Submit?':>8}"
    )
    print(header)
    print("-" * len(header))

    for p in problems:
        flag = "YES" if p["submission_ready"] else "-"
        print(
            f"{p['problem']:<36} "
            f"{p['num_evals']:>5} "
            f"{p['num_providers']:>3}({p['unique_models']}u) "
            f"{p['fail_rate']:>7.2%} "
            f"{p['target_fail_rate']:>7.2%} "
            f"{p.get('strong_wrong_output_rate', 0.0):>8.2%} "
            f"{p['stability_score']:>7.2f} "
            f"{p['semantic_failure_weight']:>5.2f} "
            f"{p['attack_score']:>6.3f} "
            f"{flag:>8}"
        )

    print("-" * len(header))
    print(
        f"{report['total_problems']} problems, "
        f"{report['submission_ready_count']} submission-ready "
        f"(>=2 strong-model wrong outputs, >=50% strong wrong-output rate)"
    )

    # Per-problem provider detail (most interesting first)
    for p in problems:
        outcome = "SUBMIT" if p["submission_ready"] else "WEAK"
        tags = ",".join(p.get("target_weaknesses", [])[:4]) or "-"
        print(f"\n-- {p['problem']}  "
              f"fail_rate={p['fail_rate']:.2%}  "
              f"target_fail_rate={p['target_fail_rate']:.2%}  "
              f"strong_wrong_rate={p.get('strong_wrong_output_rate', 0.0):.2%}  "
              f"attack_score={p['attack_score']:.3f}  "
              f"[{outcome}]  tags={tags}")
        for prov in p["providers"]:
            status = "PASS" if prov["success"] else "FAIL"
            reason = (prov.get("reason") or "")[:120]
            print(f"    {prov['label']:<24} {status:<4} {prov['failure_type']:<16} {reason}")
        experiment = p.get("control_experiment")
        if experiment:
            print(f"    control delta={experiment['delta']:.2%} "
                  f"(attack={experiment['attack_failure_rate']:.2%}, control={experiment['control_failure_rate']:.2%})")
        clusters = p.get("failure_clusters", {})
        if clusters.get("count"):
            print(f"    strong wrong-output consistency: shape={clusters['shape_consistency']:.2%}, exact={clusters['exact_consistency']:.2%}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Analyze promptfoo eval results — rank problems by how well they defeat models."
    )
    parser.add_argument("--db", default=str(ROOT / ".promptfoo" / "promptfoo.db"), help="Path to promptfoo.db.")
    parser.add_argument("--eval-id", help="Only analyze one eval run.")
    parser.add_argument("--eval-ids", help="Comma-separated eval IDs to analyze together, useful for stability repeats.")
    parser.add_argument("--min-results", type=int, default=1, help="Skip problems with fewer than N provider results.")
    parser.add_argument(
        "--target-models",
        default=",".join(DEFAULT_TARGET_MODELS),
        help="Comma-separated evaluated model labels retained in the general metrics.",
    )
    parser.add_argument(
        "--strong-models",
        default=",".join(DEFAULT_STRONG_MODELS),
        help="Comma-separated model labels whose semantic failures drive attack_score and promotion.",
    )
    parser.add_argument("--json", action="store_true", help="Print compact JSON.")
    parser.add_argument("--table", action="store_true", default=True, help="Print human-readable table (default).")
    parser.add_argument("--no-table", action="store_false", dest="table", help="Suppress table output.")
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        sys.stderr.write(f"database not found: {db_path}\n")
        return 1

    target_models = [item.strip() for item in args.target_models.split(",") if item.strip()]
    strong_models = [item.strip() for item in args.strong_models.split(",") if item.strip()]
    eval_ids = [item.strip() for item in (args.eval_ids or "").split(",") if item.strip()]
    report = analyze(
        db_path,
        eval_id=args.eval_id,
        eval_ids=eval_ids or None,
        min_results=args.min_results,
        target_models=target_models,
        strong_models=strong_models,
    )

    if args.json:
        text = json.dumps(report, ensure_ascii=False, separators=(",", ":"))
        sys.stdout.buffer.write(text.encode("utf-8"))
        sys.stdout.buffer.write(b"\n")
    else:
        _print_table(report)
        if args.table:
            print(f"\nEval runs: {', '.join(report['eval_ids'])}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
