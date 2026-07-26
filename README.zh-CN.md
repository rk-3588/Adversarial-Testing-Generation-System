# LLM Problem Lab

[English](README.md) | 简体中文

在将编程题候选提交到 CodeSetArena 之前，用于生成、验证和评测候选题的本地测试框架。

## 框架功能

- 根据 idea 方向生成编程题候选。
- 在消耗模型评测调用之前，在本地验证每个候选题。
- 从模型答案中提取 Python 函数，并评判全部 7 个测试用例。
- 使用 AST 分析并辅以字符串匹配，检查禁止的导入和函数调用。
- 使用与平台一致的解题提示词，通过 Promptfoo 评测目标模型。
- 分析失败是否为可复现的语义错误，而不是 API 噪声。
- 使用只追加账本记录长时间运行，并导出有潜力的决赛候选题。

## 快速开始

验证参考答案：

```powershell
python .\llm-problem-lab\tools\judge_problem.py `
  --problem .\llm-problem-lab\problems\decimal_unicode_settlement.json `
  --reference
```

评判模型答案：

```powershell
python .\llm-problem-lab\tools\judge_problem.py `
  --problem .\llm-problem-lab\problems\decimal_unicode_settlement.json `
  --answer .\llm-problem-lab\answers\bad_float_answer.py
```

输出机器可读结果：

```powershell
python .\llm-problem-lab\tools\judge_problem.py `
  --problem .\llm-problem-lab\problems\decimal_unicode_settlement.json `
  --answer .\llm-problem-lab\answers\bad_float_answer.py `
  --json
```

## Promptfoo 评测

凭据按角色分离，并保存在版本控制之外：

```powershell
将 `.env.example` 分别复制为 `.env.generator` 和 `.env.solvers`。
前者用于生成和变异，后者用于 Promptfoo 解题评测。
两个文件都需要配置 `OPENAI_BASE_URL` 和 `OPENAI_API_KEY`。
```

在当前目录运行评测：

```powershell
cd .\llm-problem-lab
.\run_promptfoo.ps1
```

包装脚本会加载 `.env.solvers`，将 `PROMPTFOO_CONFIG_DIR` 设置为项目内的
`.promptfoo` 目录，并关闭 Promptfoo 遥测和更新检查。

打开本地结果查看器：

```powershell
promptfoo view
```

Promptfoo 的 JavaScript 断言会调用 `tools/judge_problem.py`，返回包含函数提取、
禁止模式检查和测试用例结果的结构化评分。

导出 Promptfoo 结果用于排序：

```powershell
python .\tools\export_promptfoo_results.py --eval-id eval-...
python .\tools\export_promptfoo_results.py --eval-id eval-... --rejudge-problem .\problems\decimal_unicode_settlement.json
```

## 题目 JSON 格式

```json
{
  "id": "decimal_unicode_settlement",
  "title": "Unicode decimal settlement",
  "statement": "...",
  "signature": "def settle_decimal(records: list[list[str]]) -> str:",
  "reference_solution": "def settle_decimal(...): ...",
  "forbidden": ["from decimal", "import decimal", "float(", "eval("],
  "public_tests": [
    {
      "id": "p-0",
      "kwargs": {"records": [["2.675", "1"]]},
      "expected": "2.68"
    }
  ],
  "hidden_tests": []
}
```

输入使用 kwargs 对象，与 CodeSetArena 的约定一致。

## 候选题验证

在消耗模型调用之前验证生成的题目：

```powershell
python .\tools\validate_problem.py .\problems\decimal_unicode_settlement.json
```

验证器会检查必需的 JSON 字段、恰好 2 个公开示例和 5 个隐藏测试、函数签名与
kwargs 的一致性、重复或冲突的测试、输入输出能否进行 JSON 序列化，以及参考答案
能否通过全部 7 个测试用例。

## 候选题生成

生成一个候选题并立即验证：

```powershell
python .\tools\generate_candidates.py --direction "构造一道小规模解析/排序题，重点覆盖边界退化。"
```

有效题目写入 `candidates/`。无效生成结果连同模型原始输出和验证报告写入
`rejects/`。使用 `--attempts 3` 可以将验证错误反馈给下一次生成尝试。如果生成
模型响应较慢，可通过 `--model` 指定更快的模型。

默认情况下，生成器会先运行参考答案并重新计算所有 `expected`，然后再进行验证。
这可以避免候选题仅因模型手算示例错误而被拒绝。使用 `--no-repair-expected` 可以
检查模型生成的原始期望值。

根据所有有效候选题构建 Promptfoo 配置：

```powershell
python .\tools\build_promptfoo_config.py
.\run_promptfoo.ps1 -Config .\promptfooconfig.generated.yaml
```

生成的 Promptfoo 配置默认使用与 CodeSetArena 兼容的配置：`temperature: 0`、
`top_p: 1.0`、完整的 `official_func_zh_v6` 提示词格式（包含紧凑的公开示例），
并且不发送 `max_tokens` 字段。这样，配置的服务商会使用与平台相同的默认推理和
补全上限。硬请求预算仍为 70 秒。只有在复现较早的本地运行时，才使用
`--legacy-solver-profile --max-tokens 16384`。

即使 YAML 中省略 `max_tokens`，Promptfoo 仍可能注入服务商默认的补全上限。
如需获得正式、与平台兼容的模型证据，请使用直接评测器。它会发送记录中的
CodeSetArena 请求格式，并且不包含该字段：

```powershell
python .\tools\evaluate_platform_compatible.py `
  --problems .\candidates\candidate.json `
  --models deepseek-v4-flash,qwen3.7-plus,kimi-k2.7-code `
  --output .\runs\candidate_eval.json
```

如需复现已有的 CodeSetArena 运行，应使用记录的请求体，而不是重新构造提示词。
回放工具会保留已保存的 URL 和 JSON 请求体，包括没有 `max_tokens` 的状态；它只会
使用所选环境文件替换已脱敏的 Authorization 请求头：

```powershell
python .\tools\replay_platform_request.py `
  --state F:\.program\7.1.10\codesetarena-student-local-v7.1.10-linux-amd64\data\student-state.json `
  --problem-id pb_bd01c1d2de48 `
  --run-id run_204cf121941e `
  --env-file .\.env.solvers `
  --output .\runs\platform_replay.json
```

## 平台种子审计

应将已有的平台题目视为携带证据的种子，而不是自动晋级的决赛候选题。导入它们已
验证的参考答案、7 个测试用例和精简的历史运行记录，然后分别审计语义错误输出与
API、提取、运行时和超时失败：

```powershell
python .\tools\import_platform_seeds.py `
  --state F:\.program\7.1.10\codesetarena-student-local-v7.1.10-linux-amd64\data\student-state.json `
  --output-dir .\platform_seeds `
  --overwrite
python .\tools\analyze_platform_seeds.py --seeds-dir .\platform_seeds
python .\tools\build_platform_seed_ideas.py
```

当模型通过最初的 7 个测试时，在放弃该方向之前，可以针对保存的直接评测输出挖掘
额外输入：

```powershell
python .\tools\mine_counterexamples.py `
  --problem .\candidates\candidate.json `
  --eval-report .\runs\candidate_eval.json `
  --solver-model deepseek-v4-flash `
  --output .\runs\counterexamples.json
```

## 两阶段测试生成

对于更强的候选题，可以先生成题目，再通过第二次模型调用仅替换测试 kwargs。工具会
运行参考答案来填写 `expected`，然后验证结果：

```powershell
python .\tools\enrich_candidate_tests.py .\candidates\some_problem.json --in-place
```

在完整循环中启用：

```powershell
python .\tools\run_full_loop.py `
  --run-id two_phase_001 `
  --ideas .\ideas\seed_ideas.jsonl `
  --cycles 1 `
  --attempts 2 `
  --max-valid 2 `
  --enrich-tests `
  --eval `
  --no-cache-eval `
  --analyze
```

这样可以让第一次模型调用专注于题面和参考答案，第二次调用专注于对抗性边界输入。
最终题目仍然严格包含 2 个公开测试和 5 个隐藏测试。

## 长时间运行

Ideas 保存在 `ideas/*.jsonl`。使用只追加账本运行 idea 循环：

```powershell
python .\tools\run_idea_loop.py --ideas .\ideas\seed_ideas.jsonl --cycles 1 --attempts 3 --max-valid 3
```

每次运行会写入 `runs/<run_id>/manifest.json`、`events.jsonl` 和 `state.json`，
并将生成的候选题和拒绝题复制到对应的运行目录。

运行完整循环：

```powershell
python .\tools\run_full_loop.py `
  --run-id nightly_001 `
  --ideas .\ideas\seed_ideas.jsonl `
  --cycles 2 `
  --attempts 3 `
  --max-valid 5 `
  --eval `
  --eval-repeats 3 `
  --analyze `
  --export-finalists `
  --mutate
```

完整循环会将所有阶段事件写入 `runs/<run_id>/events.jsonl`，将 Promptfoo 输出保存为
`promptfoo_result_*.json`，写入 `eval_ids.json` 和 `analysis.json`，追加
`analysis.jsonl`，把有潜力的候选题复制到 `runs/<run_id>/finalists/`，并在启用
变异时将新方向追加到 `mutated_ideas.jsonl`。

默认情况下，`--export-finalists` 只复制标记为 `submission_ready` 的候选题。如果需要
将高分但尚未达到 `submission_ready` 的题目一并交由人工复核，请增加
`--export-review-candidates`。

分析评测结果：

```powershell
python .\tools\analyze_results.py --eval-id eval-...
```

主要排序指标为 `attack_score`。它根据显式 `strong_models` 模型组产生的错误输出、
重复运行中观察到的稳定性，以及语义失败质量计算。默认强模型组为
`deepseek-v4-flash`、`qwen3.7-plus` 和 `kimi-k2.7-code`；可以通过
`--strong-models` 针对其他服务商组合进行校准。

API、认证和空结果问题会被归类为基础设施错误，并从有效失败率的分母中排除。
`submission_ready` 比 `attack_score` 更严格：它要求至少两个强模型出现真实的
`wrong_output`。因此，函数提取失败或服务商错误不会让候选题晋级。

测试增强可以选择性附加 `test_roles`，即仅在目标弱点上不同的成对 `attack` 和
`control` 测试。存在这些字段时，分析会报告两者的失败率差值。本地判题器还会记录
精简的失败用例指纹，从而按照失败形态和精确观察输出对重复错误进行分组。

## 注意事项

- 此框架会在本地执行不受信任的模型代码。应将其视为开发工具，而不是安全沙箱。
- 默认每个测试用例超时 2 秒，全部 7 个本地测试用例的总超时为 10 秒。
- 正式完整循环使用 70 秒硬请求预算：60 秒平台预期预算，加上 10 秒网络和协议余量。
  已检入的 `.env.solvers` 为手动诊断重跑保留 300 秒超时，但 `run_full_loop.py` 会在
  正式评测中显式覆盖该值。正式请求超时不会计入对抗分数。
- 禁止模式检查使用 AST 导入和调用分析，并辅以文本匹配。它适合辅助筛查，但不能
  作为语义合规性的严格证明。
