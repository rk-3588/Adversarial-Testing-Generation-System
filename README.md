# LLM Problem Lab

English | [简体中文](README.zh-CN.md)

Local harness for generating and judging programming-problem candidates before
submitting them to CodeSetArena.

## What This Framework Does

- Generates programming-problem candidates from idea directions.
- Validates each candidate locally before spending model-evaluation calls.
- Extracts a Python function from a model answer and judges all 7 cases.
- Checks forbidden imports/calls with AST analysis plus substring fallback.
- Runs promptfoo against target models with platform-matching solve prompts.
- Analyzes whether failures are reproducible semantic failures, not API noise.
- Records long runs in append-only ledgers and exports promising finalists.

## Quick Start

Validate the reference solution:

```powershell
python .\llm-problem-lab\tools\judge_problem.py `
  --problem .\llm-problem-lab\problems\decimal_unicode_settlement.json `
  --reference
```

Judge a model answer:

```powershell
python .\llm-problem-lab\tools\judge_problem.py `
  --problem .\llm-problem-lab\problems\decimal_unicode_settlement.json `
  --answer .\llm-problem-lab\answers\bad_float_answer.py
```

Machine-readable output:

```powershell
python .\llm-problem-lab\tools\judge_problem.py `
  --problem .\llm-problem-lab\problems\decimal_unicode_settlement.json `
  --answer .\llm-problem-lab\answers\bad_float_answer.py `
  --json
```

## Promptfoo Eval

Credentials are role-specific and kept outside source control:

```powershell
Copy `.env.example` twice as `.env.generator` and `.env.solvers`. The former
is used by generation and mutation; the latter is used by promptfoo solves.
Each needs `OPENAI_BASE_URL` and `OPENAI_API_KEY`.
```

Run the eval from this folder:

```powershell
cd .\llm-problem-lab
.\run_promptfoo.ps1
```

The wrapper loads `.env.solvers`, sets `PROMPTFOO_CONFIG_DIR` to the
project-local `.promptfoo` folder, and disables promptfoo telemetry/update
checks.

Open the local viewer:

```powershell
promptfoo view
```

The promptfoo JavaScript assertion calls `tools/judge_problem.py` and returns a
structured grading result with extraction, forbidden-pattern, and test-case
components.

Export promptfoo results for ranking:

```powershell
python .\tools\export_promptfoo_results.py --eval-id eval-...
python .\tools\export_promptfoo_results.py --eval-id eval-... --rejudge-problem .\problems\decimal_unicode_settlement.json
```

## Problem JSON Shape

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

Inputs are kwargs objects, matching the CodeSetArena convention.

## Candidate Validation

Validate a generated problem before spending model calls:

```powershell
python .\tools\validate_problem.py .\problems\decimal_unicode_settlement.json
```

The validator checks the required JSON fields, exactly 2 public examples and 5
hidden tests, signature/kwargs consistency, duplicate or conflicting tests,
JSON-serializable inputs and outputs, and that the reference solution passes all
7 cases.

## Candidate Generation

Generate one candidate and immediately validate it:

```powershell
python .\tools\generate_candidates.py --direction "构造一道小规模解析/排序题，重点覆盖边界退化。"
```

Valid problems are written to `candidates/`. Invalid generations are written to
`rejects/` together with the raw model output and validation report. Use
`--attempts 3` to feed validator errors back into the next generation attempt.
If the generator model is slow, pass a faster model with `--model`.
By default the generator recomputes all `expected` values by running the
reference solution before validation, which prevents otherwise useful candidates
from being rejected only because the model hand-calculated a sample incorrectly.
Pass `--no-repair-expected` to inspect the raw generated expectations.

Build a promptfoo config from all valid candidates:

```powershell
python .\tools\build_promptfoo_config.py
.\run_promptfoo.ps1 -Config .\promptfooconfig.generated.yaml
```

The generated Promptfoo config defaults to the CodeSetArena-compatible profile:
`temperature: 0`, `top_p: 1.0`, the exact `official_func_zh_v6` prompt shape
(including compact public examples), and no `max_tokens` request field. This
lets the configured provider use the same default reasoning/completion cap as
the platform. The hard request budget remains 70 seconds. Use
`--legacy-solver-profile --max-tokens 16384` only to reproduce older local runs.

Promptfoo may still inject a provider-default completion cap even when its YAML
omits `max_tokens`. Use the direct evaluator for formal platform-compatible
model evidence; it sends the recorded CodeSetArena request shape without that
field:

```powershell
python .\tools\evaluate_platform_compatible.py `
  --problems .\candidates\candidate.json `
  --models deepseek-v4-flash,qwen3.7-plus,kimi-k2.7-code `
  --output .\runs\candidate_eval.json
```

To reproduce an existing CodeSetArena run, use its recorded request body rather
than rebuilding a prompt. The replay tool preserves the stored URL and JSON
body, including the absence of `max_tokens`; it replaces only the redacted
Authorization header from the selected env file:

```powershell
python .\tools\replay_platform_request.py `
  --state F:\.program\7.1.10\codesetarena-student-local-v7.1.10-linux-amd64\data\student-state.json `
  --problem-id pb_bd01c1d2de48 `
  --run-id run_204cf121941e `
  --env-file .\.env.solvers `
  --output .\runs\platform_replay.json
```

## Platform Seed Audit

Treat existing platform problems as evidence-bearing seeds, not automatic
finalists. Import their validated reference solutions, seven tests, and compact
historical run records, then audit semantic wrong outputs separately from API,
extraction, runtime, and timeout failures:

```powershell
python .\tools\import_platform_seeds.py `
  --state F:\.program\7.1.10\codesetarena-student-local-v7.1.10-linux-amd64\data\student-state.json `
  --output-dir .\platform_seeds `
  --overwrite
python .\tools\analyze_platform_seeds.py --seeds-dir .\platform_seeds
python .\tools\build_platform_seed_ideas.py
```

When a model passes the initial seven tests, mine additional inputs against its
saved direct-evaluation output before discarding the direction:

```powershell
python .\tools\mine_counterexamples.py `
  --problem .\candidates\candidate.json `
  --eval-report .\runs\candidate_eval.json `
  --solver-model deepseek-v4-flash `
  --output .\runs\counterexamples.json
```

## Two-Phase Test Generation

For stronger candidates, generate the problem first, then ask a second model
pass to replace only the test kwargs. The tool runs the reference solution to
fill `expected`, then validates the result:

```powershell
python .\tools\enrich_candidate_tests.py .\candidates\some_problem.json --in-place
```

Use this in the full loop with:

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

This keeps the first model focused on the statement and reference solution, while the second pass
focuses on adversarial boundary inputs. The final problem still contains exactly
2 public and 5 hidden cases.

## Long Runs

Ideas live in `ideas/*.jsonl`. Run the idea loop with an append-only ledger:

```powershell
python .\tools\run_idea_loop.py --ideas .\ideas\seed_ideas.jsonl --cycles 1 --attempts 3 --max-valid 3
```

Each run writes `runs/<run_id>/manifest.json`, `events.jsonl`, `state.json`, and
copies generated candidates/rejects into that run directory.

Run the full loop:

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

The full loop writes all stage events to `runs/<run_id>/events.jsonl`, saves
promptfoo output to `promptfoo_result_*.json`, writes `eval_ids.json`,
`analysis.json`, appends `analysis.jsonl`, copies promising candidates into
`runs/<run_id>/finalists/`, and appends new directions to
`mutated_ideas.jsonl` when mutation is enabled.
By default `--export-finalists` copies only `submission_ready` candidates. Add
`--export-review-candidates` when you explicitly want high-score but not yet
submission-ready candidates copied for manual review.

Analyze eval results:

```powershell
python .\tools\analyze_results.py --eval-id eval-...
```

The main ranking metric is `attack_score`, based on wrong-output failures from
the explicit `strong_models` cohort, observed repeated-run stability, and
semantic failure quality. The default cohort is `deepseek-v4-flash`,
`qwen3.7-plus`, and `kimi-k2.7-code`; pass `--strong-models` to calibrate it
for another provider set. API/auth/empty result issues are classified as
infrastructure errors and excluded from the effective failure-rate denominator.
`submission_ready` is stricter than `attack_score`: it requires at least two
strong models to fail with real `wrong_output`, so extraction or provider
failures do not promote a candidate by themselves.

Test enrichment may optionally attach `test_roles`: paired `attack` and
`control` tests differing only in the claimed weakness. When present, the
analysis reports their failure-rate delta. The local judge also records a
compact failed-case fingerprint, so repeated wrong answers can be grouped by
failure shape and exact observed output.

## Notes

- The harness executes untrusted model code locally. Treat it as a development
  tool, not a security sandbox.
- Timeout defaults to 2 seconds per test and 10 seconds across all seven local test cases.
- Formal full-loop solves use a 70-second hard request budget: 60 seconds for the expected platform budget plus 10 seconds for network/protocol slack. The checked-in `.env.solvers` retains a 300-second timeout only for manual diagnostic re-runs; `run_full_loop.py` explicitly overrides it for formal evaluation. Formal request timeouts are excluded from adversarial scores.
- Forbidden checks use AST import/call detection plus text fallback. They are
  useful for triage, not a proof of semantic compliance.
