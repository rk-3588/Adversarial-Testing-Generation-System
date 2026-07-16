# Problem Generation Framework

## Goals

The framework separates four concerns:

1. Idea supply: stable human-readable directions in `ideas/*.jsonl`.
2. Candidate generation: model output is converted to one problem JSON.
3. Candidate validation: local validator rejects malformed or self-inconsistent problems.
4. Model evaluation: promptfoo measures whether valid candidates fool target models.
5. Stability analysis: repeated evals distinguish reproducible failures from noise.
6. Iteration/export: hard candidates are copied to finalists and used to mutate ideas.

This separation keeps long runs restartable and debuggable.

## Idea Format

Each line in an idea file is a JSON object:

```json
{"id":"stable_sort_edges","tags":["sorting"],"direction":"...", "notes":"..."}
```

`direction` is passed directly into `prompts/generate_problem.txt`.
Use ideas to encode broad families, not one-off hidden tests.

## Run Ledger

`tools/run_idea_loop.py` creates:

```text
runs/<run_id>/
  manifest.json
  events.jsonl
  state.json
  promptfooconfig.yaml
  promptfoo_result_*.json
  eval_ids.json
  analysis.json
  analysis.jsonl
  finalists/
```

Every attempt appends one event with command, model, base URL, idea id, elapsed
time, generated candidate paths, and validation summaries. The ledger is append
only; failed runs leave useful evidence instead of disappearing.

## Iteration Levels

Level 1: `generate_candidates.py --attempts N`
uses validator feedback to repair a single candidate.

Level 2: `run_idea_loop.py`
cycles through ideas for long runs, records outcomes, and can resume.

Level 3: `enrich_candidate_tests.py`
implements the two-phase strategy: keep a validated problem statement and
reference solution, ask a second model pass for stronger kwargs-only tests, run
the reference solution to fill `expected`, then validate exactly 2 public and 5
hidden cases.

Level 4: `run_full_loop.py`
generates candidates, builds a run-local promptfoo config, optionally repeats
the same eval several times, analyzes only those eval IDs, exports finalists,
and mutates idea directions. Pass `--enrich-tests` to insert Level 3 between
generation and promptfoo evaluation.

## Scoring

The main analysis metric is no longer generic discrimination. The goal is to
find candidates that make target coding models fail reproducibly.

`tools/analyze_results.py` computes:

- `target_fail_rate`: failure rate on strong target models, by default
  `deepseek-v4-flash,qwen3.7-plus,qwen-coder-turbo,glm-5.2,kimi-k2.7-code`.
- `weak_fail_rate`: failure rate on non-target models.
- `stability_score`: repeated-run consistency for each problem/model pair. If
  a model appears only once, stability is unknown and treated as 1.0; use
  `--eval-repeats 3` or more before treating a candidate as stable.
- `semantic_failure_weight`: prefers deterministic wrong-output failures over
  forbidden-rule, extraction, runtime, and timeout failures.
- `attack_score`: target_fail_rate × stability × semantic weighting.
- `broken_suspicion`: flags cases where all failures look like infrastructure,
  extraction, runtime, or timeout issues rather than real semantic mistakes.
- `submission_ready`: requires reproducible target-model failures and at least
  two target models with `wrong_output`; extraction/infra failures do not make a
  problem submission-ready.

`discrimination` can still be useful diagnostically, but it is not the primary
ranking objective.

Infrastructure failures such as API 401, empty grading reasons, or historical
`failed 0/0` assertion bugs are excluded from effective fail-rate denominators.
This keeps network/provider incidents from masquerading as strong problems.
Finalist export copies only `submission_ready` candidates by default. Use
`--export-review-candidates` to additionally copy high-score non-broken
candidates for manual review.

## Recommended Flow

Generate candidates:

```powershell
python .\tools\run_idea_loop.py --ideas .\ideas\seed_ideas.jsonl --cycles 1 --attempts 3
```

Build promptfoo config from valid candidates:

```powershell
python .\tools\build_promptfoo_config.py --pattern "*.json"
```

Enrich a valid candidate's tests:

```powershell
python .\tools\enrich_candidate_tests.py .\candidates\config_parser.json --in-place
```

Evaluate:

```powershell
.\run_promptfoo.ps1 -Config .\promptfooconfig.generated.yaml
```

Full loop with stability repeats and finalist export:

```powershell
python .\tools\run_full_loop.py `
  --ideas .\ideas\seed_ideas.jsonl `
  --cycles 2 `
  --attempts 3 `
  --max-valid 5 `
  --eval `
  --no-cache-eval `
  --eval-repeats 3 `
  --analyze `
  --export-finalists `
  --mutate
```

Offline checks before a long run:

```powershell
$files = Get-ChildItem tools -Filter *.py | ForEach-Object { $_.FullName }
python -m py_compile @files
python .\tools\validate_problem.py .\candidates\config_parser.json --json
python .\tools\run_full_loop.py --run-id smoke_full_analyze --cycles 0 --analyze
```
