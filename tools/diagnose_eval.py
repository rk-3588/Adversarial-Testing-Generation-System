#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
诊断工具：详细分析promptfoo评估结果

用法:
  python tools/diagnose_eval.py --eval-id eval-xxx
  python tools/diagnose_eval.py --problem problem_name
  python tools/diagnose_eval.py --latest
"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from failure_classifier import classify_failure

# 设置Windows控制台UTF-8输出
if sys.platform == 'win32':
    import codecs
    sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, 'strict')
    sys.stderr = codecs.getwriter('utf-8')(sys.stderr.buffer, 'strict')

ROOT = Path(__file__).resolve().parent.parent


def load_db():
    db_path = ROOT / ".promptfoo" / "promptfoo.db"
    if not db_path.exists():
        print(f"Error: Database not found at {db_path}")
        sys.exit(1)
    return sqlite3.connect(db_path)


def get_latest_eval_id(con):
    """获取最新的评估ID"""
    cur = con.execute("SELECT id FROM evals ORDER BY created_at DESC LIMIT 1")
    row = cur.fetchone()
    return row[0] if row else None


def explain_failure_type(failure_type: str) -> str:
    """解释失败类型"""
    explanations = {
        "extraction_error": "[X] 模型输出了代码，但无法提取出正确的函数定义（可能是格式问题、函数名错误、或包含解释文字）",
        "wrong_output": "[X] 代码成功运行，但输出结果与预期不符（这是真正的语义错误）",
        "runtime_error": "[X] 代码执行时抛出异常（语法正确但运行时出错）",
        "timeout": "[T] 代码执行超时（可能是死循环或复杂度过高）",
        "case_timeout": "[T] 单个测试用例超时",
        "wall_timeout": "[T] 总体执行时间超时",
        "forbidden": "[F] 代码使用了禁止的模块或函数",
        "infrastructure_error": "[!] 基础设施错误（API失败、认证错误等，与题目无关）",
        "response_truncated": "[!] 响应被 token 上限截断，不能用于评估代码能力",
        "response_slow": "[!] 响应超过 70 秒解题预算，保留代码诊断但不计入题目难度",
        "solve_timeout": "[!] 在正式 70 秒解题预算内未得到响应，不计入题目难度",
        "passed": "[OK] 通过所有测试",
    }
    return explanations.get(failure_type, f"未知类型: {failure_type}")


def diagnose_eval(con, eval_id: str):
    """诊断一个评估的详细结果"""

    print(f"\n{'='*80}")
    print(f"诊断评估: {eval_id}")
    print(f"{'='*80}\n")

    # 获取所有结果
    cur = con.execute("""
        SELECT provider, test_case, response, error, success, score, grading_result, latency_ms
        FROM eval_results
        WHERE eval_id = ?
        ORDER BY test_idx
    """, (eval_id,))

    results = cur.fetchall()
    if not results:
        print(f"未找到评估结果: {eval_id}")
        return

    # 按问题分组
    problems = {}
    for row in results:
        provider_json = row[0]
        test_case_json = row[1]
        response = row[2]
        error = row[3]
        success = row[4]
        score = row[5]
        grading_json = row[6]
        latency_ms = row[7]

        provider = json.loads(provider_json) if provider_json else {}
        test_case = json.loads(test_case_json) if test_case_json else {}
        grading = json.loads(grading_json) if grading_json else {}

        problem_name = test_case.get("description", "unknown")
        provider_label = provider.get("label", "unknown")

        if problem_name not in problems:
            problems[problem_name] = []

        problems[problem_name].append({
            "provider": provider_label,
            "response": response,
            "error": error,
            "success": success,
            "score": score,
            "latency_ms": latency_ms,
            "grading": grading
        })

    # 逐个问题分析
    for problem_name, results in problems.items():
        print(f"\n{'─'*80}")
        print(f"问题: {problem_name}")
        print(f"{'─'*80}\n")

        # 统计
        total = len(results)
        passed = sum(1 for r in results if r["success"])
        failed = total - passed

        print(f"[统计] 总体:")
        print(f"  通过: {passed}/{total} ({passed/total*100:.1f}%)")
        print(f"  失败: {failed}/{total} ({failed/total*100:.1f}%)")
        print()

        # 按失败类型分类
        failure_types = {}
        for r in results:
            if not r["success"]:
                reason = r["grading"].get("reason", "")

                ftype = classify_failure(reason, bool(r["success"]), r["response"], r.get("latency_ms"))

                failure_types[ftype] = failure_types.get(ftype, 0) + 1

        if failure_types:
            print(f"[失败类型分布]:")
            for ftype, count in sorted(failure_types.items(), key=lambda x: -x[1]):
                print(f"  {explain_failure_type(ftype)}")
                print(f"     数量: {count}/{failed} ({count/failed*100:.1f}%)")
            print()

        # 逐个模型详细分析
        print(f"[逐个模型详细分析]:\n")
        for r in results:
            print(f"  Provider: {r['provider']}")
            print(f"  状态: {'[PASS]' if r['success'] else '[FAIL]'}")
            print(f"  分数: {r['score']:.2f}")

            if not r["success"]:
                reason = r["grading"].get("reason", "")

                ftype = classify_failure(reason, bool(r["success"]), r["response"], r.get("latency_ms"))
                if ftype in {"response_truncated", "response_slow"}:
                    print(f"  失败类型: {explain_failure_type(ftype)}")
                elif ftype == "extraction_error":
                    print(f"  失败类型: {explain_failure_type('extraction_error')}")
                    print(f"\n  [详细分析]:")
                    print(f"     模型生成了 {len(r['response'])} 字符的输出")
                    print(f"     但无法提取函数定义")
                    print(f"\n  [模型输出前500字符]:")
                    if r['response']:
                        try:
                            resp_data = json.loads(r['response'])
                            output = resp_data.get('output', r['response'])
                        except:
                            output = r['response']
                        print(f"     {output[:500]}")

                elif ftype == "wrong_output":
                    print(f"  失败类型: {explain_failure_type('wrong_output')}")
                    print(f"\n  [详细分析]:")

                    # 提取失败的测试用例
                    failed_cases = []
                    for line in reason.split("; "):
                        if "expected" in line and "got" in line:
                            parts = line.split(":")
                            if len(parts) >= 2:
                                case_id = parts[0].strip()
                                expected_start = line.find("expected") + 9
                                got_start = line.find("got")
                                if got_start > expected_start:
                                    expected = line[expected_start:got_start].strip()
                                    got = line[got_start+4:].strip()
                                    failed_cases.append({
                                        "id": case_id,
                                        "expected": expected[:100],
                                        "got": got[:100]
                                    })

                    if failed_cases:
                        print(f"     失败的测试用例: {len(failed_cases)}")
                        for i, case in enumerate(failed_cases[:3], 1):
                            print(f"\n     Case {i}: {case['id']}")
                            print(f"       期望: {case['expected']}")
                            print(f"       实际: {case['got']}")

                else:
                    print(f"  失败原因:")
                    print(f"     {reason[:500]}")

            print()

    print(f"\n{'='*80}\n")


def diagnose_by_problem(con, problem_name: str):
    """按问题名称诊断所有相关评估"""

    print(f"\n{'='*80}")
    print(f"诊断问题: {problem_name}")
    print(f"{'='*80}\n")

    # 查找所有包含该问题的评估
    cur = con.execute("""
        SELECT DISTINCT eval_id
        FROM eval_results
        WHERE test_case LIKE ?
        ORDER BY created_at DESC
    """, (f'%{problem_name}%',))

    eval_ids = [row[0] for row in cur.fetchall()]

    if not eval_ids:
        print(f"未找到包含问题 '{problem_name}' 的评估")
        return

    print(f"找到 {len(eval_ids)} 个相关评估:\n")
    for eval_id in eval_ids:
        diagnose_eval(con, eval_id)


def main():
    parser = argparse.ArgumentParser(description="详细诊断promptfoo评估结果")
    parser.add_argument("--eval-id", help="评估ID")
    parser.add_argument("--problem", help="问题名称")
    parser.add_argument("--latest", action="store_true", help="诊断最新的评估")
    args = parser.parse_args()

    con = load_db()

    if args.latest:
        eval_id = get_latest_eval_id(con)
        if eval_id:
            print(f"最新评估ID: {eval_id}")
            diagnose_eval(con, eval_id)
        else:
            print("未找到评估记录")
    elif args.eval_id:
        diagnose_eval(con, args.eval_id)
    elif args.problem:
        diagnose_by_problem(con, args.problem)
    else:
        parser.print_help()

    con.close()


if __name__ == "__main__":
    main()
