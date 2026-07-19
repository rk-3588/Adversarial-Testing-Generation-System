"""Convert high-confidence platform audit findings into bounded mutation directions."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent


def direction_for(seed: dict[str, Any]) -> str:
    failures = seed.get("recurring_semantic_failures", [])
    dominant = failures[0]["signals"][0] if failures else {}
    weaknesses = "、".join(seed.get("target_weaknesses", [])) or "已观测语义规则"
    return (
        f"以平台种子 {seed['problem_id']} 的已验证弱点为基础，构造一道新的、小规模且自包含的 Python 函数题。"
        f"重点是 {weaknesses}。历史上模型在测试 {dominant.get('case_id')} 将期望 "
        f"{json.dumps(dominant.get('expected'), ensure_ascii=False)} 错答为 "
        f"{json.dumps(dominant.get('actual'), ensure_ascii=False)}。"
        "保留这一机制但更换业务外壳、函数名和输入数据；不要复制原题面或原测试。"
        "必须给出清晰边界、确定排序规则和可在 1 秒内运行的参考解；避免依赖超时、异常或提取失败。"
        "设计一个输出不同的攻击/对照测试对，令攻击测试触发该规则而对照测试移除它。"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Build generation ideas from validated platform seed findings.")
    parser.add_argument("--audit", default=str(ROOT / "platform_seeds" / "audit.json"))
    parser.add_argument("--output", default=str(ROOT / "ideas" / "platform_validated_seeds.jsonl"))
    args = parser.parse_args()

    audit: dict[str, Any] = json.loads(Path(args.audit).read_text(encoding="utf-8"))
    selected = [seed for seed in audit.get("seeds", []) if seed.get("promotion_status") == "validated_mutation_seed"]
    rows: list[dict[str, Any]] = []
    for seed in selected:
        rows.append(
            {
                "id": f"platform_mutation_{seed['problem_id']}",
                "direction": direction_for(seed),
                "source_problem_id": seed["problem_id"],
                "target_weaknesses": seed.get("target_weaknesses", []),
                "evidence": seed.get("recurring_semantic_failures", [])[:1],
            }
        )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(json.dumps({"output": str(output), "idea_count": len(rows), "source_audit": str(args.audit)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
