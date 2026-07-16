from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

# Ensure sibling tools are importable when run from the project root.
_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from analyze_results import analyze
from build_promptfoo_config import ROOT
from env_config import load_env_file
from generate_candidates import chat_completion, load_api_key

# ── helpers ────────────────────────────────────────────────────────────────


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _render_template(template: str, values: dict[str, str]) -> str:
    rendered = template
    for key, value in values.items():
        rendered = rendered.replace("{{" + key + "}}", value)
    return rendered


def _append_jsonl(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")


# ── failure summary ────────────────────────────────────────────────────────


def _classify_failure(prov: dict[str, Any]) -> str:
    """Classify a single provider failure into a coarse category."""
    reason = (prov.get("reason") or "").lower()
    if prov.get("success"):
        return "passed"

    # Check specific error signals first.
    if "wall-timeout" in reason or "timed out" in reason:
        return "wall_timeout"
    if "extraction_error" in reason or "could not extract" in reason:
        return "extraction_error"
    if "forbidden" in reason:
        return "forbidden"
    if "wrong_output" in reason or "expected" in reason:
        return "wrong_output"
    if "timeout" in reason:
        return "case_timeout"
    if "error" in reason:
        return "runtime_error"
    return "unknown"


def build_failure_analysis(problem: dict[str, Any]) -> str:
    """Produce a compact human-readable failure analysis for the mutation prompt."""
    providers = problem.get("providers", [])
    cats = Counter(_classify_failure(p) for p in providers)
    lines = []

    total = len(providers)
    failed = total - cats.get("passed", 0)

    if cats.get("extraction_error", 0):
        lines.append(
            f"- 函数提取失败: {cats['extraction_error']}/{total} 个模型 "
            f"（输出不符合要求的代码格式，如包裹 Markdown、签名不匹配）"
        )
    if cats.get("forbidden", 0):
        lines.append(
            f"- 使用了被禁止的模式: {cats['forbidden']}/{total} 个模型 "
            f"（如使用了 float() 而非精确数值计算）"
        )
    if cats.get("wrong_output", 0):
        lines.append(
            f"- 输出结果错误: {cats['wrong_output']}/{total} 个模型 "
            f"（逻辑接近正确但边界或细节处理有误）"
        )
    if cats.get("wall_timeout", 0):
        lines.append(
            f"- 解题超时: {cats['wall_timeout']}/{total} 个模型 "
            f"（整体解题时间超过限制，算法效率不足或陷入死循环）"
        )
    if cats.get("runtime_error", 0):
        lines.append(
            f"- 运行时错误: {cats['runtime_error']}/{total} 个模型 "
            f"（代码抛出异常，未能完整执行）"
        )
    if cats.get("case_timeout", 0):
        lines.append(
            f"- 单测超时: {cats['case_timeout']}/{total} 个模型 "
            f"（个别测试用例执行超时）"
        )
    if cats.get("unknown", 0):
        lines.append(f"- 其他原因失败: {cats['unknown']}/{total} 个模型")

    if not lines:
        lines.append("- 所有模型均通过（此题无对抗价值）")

    # Add per-model detail for the hardest cases
    failed_providers = [p for p in providers if not p["success"]]
    if failed_providers:
        lines.append("\n典型失败详情:")
        for fp in failed_providers[:5]:
            reason = (fp.get("reason") or "no detail")[:150]
            lines.append(f"  [{fp['label']}] {reason}")

    return "\n".join(lines)


# ── problem context lookup ──────────────────────────────────────────────────


def _lookup_problem_context(problem_name: str) -> dict[str, str] | None:
    """Try to find the original problem JSON in candidates/ or problems/."""
    for folder in ["candidates", "problems"]:
        candidate_dir = ROOT / folder
        if not candidate_dir.exists():
            continue
        for candidate_path in sorted(candidate_dir.glob("*.json")):
            try:
                data = json.loads(candidate_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            if not isinstance(data, dict):
                continue
            pid = str(data.get("id", ""))
            title = str(data.get("title", ""))
            # Match by id or title (DB description may store either).
            # Case-insensitive — DB description format varies across eval runs.
            pn_lower = problem_name.lower()
            pid_lower = pid.lower()
            title_lower = title.lower()

            direct = pn_lower in (pid_lower, title_lower) or pid_lower in pn_lower or title_lower in pn_lower
            if not direct:
                # Word-level fallback: older eval runs may swap word order
                # or use a slightly different phrasing.
                pn_words = {w for w in pn_lower.replace("_", " ").split() if len(w) > 2}
                id_words = {w for w in pid_lower.replace("_", " ").split() if len(w) > 2}
                t_words = {w for w in title_lower.split() if len(w) > 2}
                if not (pn_words & (id_words | t_words)):
                    continue  # no meaningful word overlap

            return {
                "id": pid or candidate_path.stem,
                "title": title,
                "statement": str(data.get("statement", ""))[:300],
                "signature": str(data.get("signature", "")),
            }
    return None


# ── mutation loop ──────────────────────────────────────────────────────────


def _extract_json_array(text: str) -> list[dict[str, Any]]:
    """Extract a JSON array from LLM output, with repair attempts."""
    stripped = text.strip()
    # Try fenced code block first.
    fenced = re.findall(r"```(?:json)?\s*([\s\S]*?)```", stripped, flags=re.IGNORECASE)
    candidates = fenced + [stripped]

    for candidate in candidates:
        candidate = candidate.strip()
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            # Try to find bracketed array region.
            start = candidate.find("[")
            end = candidate.rfind("]")
            if start != -1 and end > start:
                try:
                    value = json.loads(candidate[start : end + 1])
                except json.JSONDecodeError:
                    continue
            else:
                continue
        if isinstance(value, list):
            return value

    raise ValueError("model output did not contain a JSON array")


def _validate_idea(idea: dict[str, Any], index: int) -> list[str]:
    """Basic validation of a generated idea. Returns a list of error strings."""
    errors = []
    if not isinstance(idea.get("id"), str) or not idea["id"].strip():
        errors.append(f"idea[{index}]: missing or empty 'id'")
    if not isinstance(idea.get("direction"), str) or not idea["direction"].strip():
        errors.append(f"idea[{index}]: missing or empty 'direction'")
    if "tags" in idea and not isinstance(idea["tags"], list):
        errors.append(f"idea[{index}]: 'tags' must be a list")
    return errors


def mutate(args: argparse.Namespace) -> int:
    """Read eval results, find hard problems, and generate mutated ideas."""
    db_path = Path(args.db)
    if not db_path.exists():
        sys.stderr.write(f"database not found: {db_path}\n")
        return 1

    # ── 1. Analyze eval results ────────────────────────────────────────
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
    hard = [
        p
        for p in report.get("problems", [])
        if p.get("attack_score", 0) >= args.min_attack_score
        or p.get("strong_wrong_output_rate", 0) >= args.min_strong_wrong_rate
        or (args.allow_overall_fail_rate and p["fail_rate"] >= args.min_fail_rate)
    ]

    if not hard:
        print(
            "No problems meet target attack thresholds "
            f"(attack_score >= {args.min_attack_score}, "
            f"strong_wrong_output_rate >= {args.min_strong_wrong_rate:.0%}). Nothing to mutate."
        )
        return 0

    # Sort hardest-first, take top-N.
    hard.sort(
        key=lambda p: (
            -p.get("attack_score", 0),
            -p.get("strong_wrong_output_rate", 0),
            -p["fail_rate"],
            -p["unique_models"],
        )
    )
    targets = hard[: args.top_n]

    print(f"Found {len(hard)} hard problem(s), mutating top {len(targets)}:\n")

    # ── 2. Set up LLM caller ───────────────────────────────────────────
    env_path = load_env_file(args.env_file)
    if args.env_file and env_path is None:
        sys.stderr.write(f"environment file not found: {args.env_file}\n")
        return 1
    base_url = os.environ.get("OPENAI_BASE_URL") or args.base_url
    model = args.model or os.environ.get("MUTATE_MODEL", "deepseek-v4-flash")
    api_key = load_api_key()
    if not api_key:
        sys.stderr.write("No API key found. Set OPENAI_API_KEY in the environment file.\n")
        return 1

    template = _read_text(Path(args.prompt))

    # ── 3. Mutate each hard problem ────────────────────────────────────
    total_generated = 0

    for problem in targets:
        problem_name = problem["problem"]
        print(
            f"-- {problem_name}  attack_score={problem.get('attack_score', 0):.3f}  "
            f"target_fail_rate={problem.get('target_fail_rate', 0):.0%}  "
            f"fail_rate={problem['fail_rate']:.0%}  models={problem['unique_models']}"
        )

        # Look up problem context from candidates/ or problems/
        context = _lookup_problem_context(problem_name)
        if not context:
            print(f"   [skip] could not locate problem JSON for {problem_name}")
            continue

        # Build failure analysis
        failure_analysis = build_failure_analysis(problem)

        # Determine which models failed/passed
        failed_labels = sorted({
            p["label"] for p in problem["providers"] if not p["success"]
        })
        passed_labels = sorted({
            p["label"] for p in problem["providers"] if p["success"]
        })
        all_failed = "是" if not passed_labels else "否"

        # Render prompt
        prompt = _render_template(
            template,
            {
                "problem_id": context["id"],
                "title": context["title"],
                "statement_summary": context["statement"],
                "signature": context["signature"],
                "fail_rate": f"{problem['fail_rate'] * 100:.0f}",
                "num_providers": str(problem["num_providers"]),
                "all_failed": all_failed,
                "failed_models": ", ".join(failed_labels) or "(无)",
                "passed_models": ", ".join(passed_labels) or "(无)",
                "failure_analysis": failure_analysis,
            },
        )

        # Call LLM
        try:
            raw = chat_completion(
                prompt=prompt,
                model=model,
                base_url=base_url,
                api_key=api_key,
                temperature=args.temperature,
                top_p=args.top_p,
                max_tokens=args.max_tokens,
                timeout=args.api_timeout,
                json_mode=not args.no_json_mode,
            )
        except Exception as exc:
            print(f"   [error] LLM call failed: {exc}")
            continue

        # Parse and validate ideas
        try:
            ideas = _extract_json_array(raw)
        except ValueError as exc:
            print(f"   [error] could not parse LLM output: {exc}")
            print(f"   raw preview: {raw[:200]}")
            continue

        valid_ideas = []
        for i, idea in enumerate(ideas):
            errs = _validate_idea(idea, i)
            if errs:
                for e in errs:
                    print(f"   [warn] {e}")
            else:
                valid_ideas.append(idea)

        if not valid_ideas:
            print(f"   [skip] no valid ideas generated")
            continue

        # ── 4. Append to ideas file ────────────────────────────────────
        output_path = Path(args.output)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        for idea in valid_ideas:
            # Tag the idea with provenance.
            idea.setdefault("tags", [])
            if "mutated" not in idea["tags"]:
                idea["tags"].append("mutated")
            if not idea.get("notes"):
                idea["notes"] = f"mutated from {context['id']} (fail_rate={problem['fail_rate']:.0%}) at {stamp}"
            else:
                idea["notes"] += f" | mutated from {context['id']} at {stamp}"

            _append_jsonl(output_path, idea)
            total_generated += 1
            print(f"   [+] {idea['id']}: {idea['direction'][:80]}...")

    print(f"\nDone. {total_generated} new idea(s) appended to {args.output}")
    return 0


# ── CLI ─────────────────────────────────────────────────────────────────────


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Mutate ideas — read eval results, find hard problems, and generate new adversarial directions."
    )
    parser.add_argument("--db", default=str(ROOT / ".promptfoo" / "promptfoo.db"), help="Path to promptfoo.db.")
    parser.add_argument("--eval-id", help="Only analyze one eval run.")
    parser.add_argument("--eval-ids", help="Comma-separated eval IDs to analyze together.")
    parser.add_argument("--min-fail-rate", type=float, default=0.5, help="Only mutate problems with fail_rate >= this.")
    parser.add_argument(
        "--allow-overall-fail-rate",
        action="store_true",
        help="Allow overall fail_rate to trigger mutation. Off by default to avoid weak-model-only loops.",
    )
    parser.add_argument(
        "--min-strong-wrong-rate",
        type=float,
        default=0.5,
        help="Mutate problems with strong-model wrong-output rate >= this.",
    )
    parser.add_argument(
        "--min-attack-score",
        type=float,
        default=0.25,
        help="Mutate problems with attack_score >= this.",
    )
    parser.add_argument("--top-n", type=int, default=5, help="Mutate at most the N hardest problems.")
    parser.add_argument("--min-results", type=int, default=1, help="Skip problems with fewer than N provider results.")
    parser.add_argument(
        "--target-models",
        default="deepseek-v4-flash,qwen3.7-plus,qwen-coder-turbo,glm-5.2,kimi-k2.7-code",
        help="Comma-separated evaluated model labels used for mutation context.",
    )
    parser.add_argument(
        "--strong-models",
        default="deepseek-v4-flash,qwen3.7-plus,kimi-k2.7-code",
        help="Comma-separated labels whose semantic failures guide mutation ranking.",
    )
    parser.add_argument("--output", default=str(ROOT / "ideas" / "mutated.jsonl"), help="Output ideas file (JSONL).")
    parser.add_argument("--prompt", default=str(ROOT / "prompts" / "mutate_ideas.txt"), help="Mutation prompt template.")
    # LLM knobs
    parser.add_argument("--model", default="gpt-5.5", help="Model for idea mutation.")
    parser.add_argument("--base-url", default="https://www.niubiapi.com/v1")
    parser.add_argument("--env-file", default=str(ROOT / ".env.generator"))
    parser.add_argument("--temperature", type=float, default=0.8)
    parser.add_argument("--top-p", type=float, default=0.95)
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--no-json-mode", action="store_true")
    parser.add_argument("--api-timeout", type=float, default=120)
    args = parser.parse_args()

    return mutate(args)


if __name__ == "__main__":
    raise SystemExit(main())
