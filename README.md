# LLM Problem Lab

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

The generated promptfoo config uses `temperature: 0`, `top_p: 1.0`, and the
same solve-prompt shape as the platform: only the complete function definition
should be returned.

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

This keeps the first model focused on题面/参考答案, while the second pass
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
- Timeout defaults to 2 seconds per test.
- Forbidden checks use AST import/call detection plus text fallback. They are
  useful for triage, not a proof of semantic compliance.
