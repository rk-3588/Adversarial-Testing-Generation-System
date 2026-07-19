"""Audit imported platform seed histories without treating runtime failures as semantic wins."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def fingerprint(case: dict[str, Any]) -> str:
    raw = json.dumps(
        {"case": case.get("case_id"), "expected": case.get("expected"), "actual": case.get("actual")},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def classify_run(run: dict[str, Any]) -> dict[str, Any]:
    if run.get("api_status") != "success":
        return {"classification": "api_error", "semantic_cases": [], "error_cases": []}
    semantic_cases = []
    error_cases = []
    for case in run.get("test_results", []):
        if case.get("verdict") == "failed":
            semantic_cases.append(case)
        elif case.get("verdict") == "error":
            error_cases.append(case)
    if semantic_cases and error_cases:
        classification = "mixed_semantic_and_runtime"
    elif semantic_cases:
        classification = "semantic_wrong_output"
    elif error_cases:
        error_types = {str(case.get("error_type") or "unknown") for case in error_cases}
        classification = "runtime_error" if "runtime_error" in error_types else "nonsemantic_error"
    elif run.get("verdict") == "passed":
        classification = "passed"
    else:
        classification = "unknown"
    return {"classification": classification, "semantic_cases": semantic_cases, "error_cases": error_cases}


def audit_seed(seed_path: Path, history_path: Path) -> dict[str, Any]:
    seed = read_json(seed_path)
    history = read_json(history_path)
    run_rows = []
    signals = []
    class_counts: Counter[str] = Counter()
    for run in history.get("runs", []):
        result = classify_run(run)
        classification = result["classification"]
        class_counts[classification] += 1
        row = {
            "run_id": run.get("run_id"),
            "model": run.get("model"),
            "base_url": run.get("base_url"),
            "classification": classification,
            "request_shape": sorted((run.get("request_body") or {}).keys()),
            "semantic_case_ids": [case.get("case_id") for case in result["semantic_cases"]],
            "error_case_ids": [case.get("case_id") for case in result["error_cases"]],
        }
        run_rows.append(row)
        for case in result["semantic_cases"]:
            signals.append(
                {
                    "run_id": run.get("run_id"),
                    "model": run.get("model"),
                    "base_url": run.get("base_url"),
                    "case_id": case.get("case_id"),
                    "expected": case.get("expected"),
                    "actual": case.get("actual"),
                    "fingerprint": fingerprint(case),
                }
            )
    clusters: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for signal in signals:
        clusters[signal["fingerprint"]].append(signal)
    recurring = [
        {
            "fingerprint": key,
            "count": len(value),
            "base_urls": sorted({str(signal.get("base_url") or "") for signal in value}),
            "signals": value,
        }
        for key, value in clusters.items()
    ]
    recurring.sort(key=lambda item: (-item["count"], item["fingerprint"]))
    semantic_models = sorted({str(signal["model"]) for signal in signals})
    semantic_endpoints = sorted({str(signal.get("base_url") or "") for signal in signals})
    clean_signal_count = sum(1 for row in run_rows if row["classification"] == "semantic_wrong_output")
    repeated_clean_cluster_count = sum(1 for cluster in recurring if cluster["count"] >= 2)
    if repeated_clean_cluster_count:
        promotion_status = "validated_mutation_seed"
    elif clean_signal_count:
        promotion_status = "single_observation"
    elif signals:
        promotion_status = "mixed_evidence"
    else:
        promotion_status = "needs_new_evidence"
    return {
        "problem_id": seed["id"],
        "seed_path": str(seed_path),
        "target_weaknesses": seed.get("target_weaknesses", []),
        "reference_valid": read_json(seed_path.with_suffix(".validation.json")).get("valid"),
        "historical_run_count": len(run_rows),
        "classification_counts": dict(sorted(class_counts.items())),
        "semantic_signal_count": len(signals),
        "clean_semantic_run_count": clean_signal_count,
        "semantic_models": semantic_models,
        "semantic_endpoints": semantic_endpoints,
        "recurring_semantic_failures": recurring,
        "promotion_status": promotion_status,
        "runs": run_rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Produce a semantic-failure audit for imported platform seeds.")
    parser.add_argument("--seeds-dir", default=str(ROOT / "platform_seeds"))
    parser.add_argument("--output", default=str(ROOT / "platform_seeds" / "audit.json"))
    args = parser.parse_args()

    seeds_dir = Path(args.seeds_dir)
    audits = []
    for history_path in sorted(seeds_dir.glob("*.history.json")):
        seed_path = history_path.with_name(history_path.name.removesuffix(".history.json") + ".json")
        if seed_path.exists():
            audits.append(audit_seed(seed_path, history_path))
    audits.sort(key=lambda item: (-item["semantic_signal_count"], item["problem_id"]))
    aggregate = Counter()
    for item in audits:
        aggregate.update(item["classification_counts"])
    report = {
        "schema_version": "platform-seed-audit.v1",
        "seed_count": len(audits),
        "aggregate_classification_counts": dict(sorted(aggregate.items())),
        "semantic_seed_count": sum(1 for item in audits if item["semantic_signal_count"]),
        "seeds": audits,
    }
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
