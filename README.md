# Orion Intelligence 12.0.0

Orion uses the existing model pool to try different solution strategies and check them against executable evidence. The Intelligence MCP server exposes 42 tools. The Red-Team server exposes three. Setup Studio and the verification CLI are included.

## Reasoning and cost controls in 12.0

Use `adaptive_solve` for a single resource budget across the solve. `efficiency` is an Orion option. Antigravity's native reasoning effort and other workflows have separate controls. Changing a profile leaves the configured models, route order and prices intact.

| Profile | Default provider attempts | Background context bytes | Code response ceiling per first attempt | Behavior |
|---|---:|---:|---:|---|
| `balanced` | 6 | 12,000 | 4,096 | Default. Test fast answers before requesting a second approach. Launch another approach after up to 300 ms on difficult code tasks. |
| `economy` | 3 | 6,000 | 2,048 | Try code candidates sequentially. Use one response for routine questions. Trim repetitive metadata. |
| `deep` | 12 | 24,000 | 6,144 | Launch eligible independent code proposals immediately. Retain longer explanations and audit details. |

Direct questions have smaller initial ceilings. A truncation can trigger one larger retry per attempted model, subject to limits. `max_rounds` bounds logical rounds. `usage.requests` counts attempts at the provider boundary, including retries and fallback attempts. A request already in flight can still be billed after an early return. Its usage is marked incomplete. Agreement alone never verifies an answer.

### Run a local search

The following `adaptive_solve` arguments compare two trusted drafts with zero provider calls. Initial screening uses public cases. The selected program must pass a full replay, any required harness or reference, and the final blind evaluation. Each independent Python stdin example has a separate working directory. The local worker pool runs up to four examples concurrently. Programs with a shared reference or harness retain their serial checks.

```json
{
  "task": "Return the integer successor",
  "kind": "code",
  "efficiency": "balanced",
  "local_only": true,
  "drafts": ["print(0)", "print(int(input()) + 1)"],
  "expected_outputs": {"-1":"0","3":"4"},
  "holdout_outputs": {"9":"10"},
  "limits": {"max_requests":0}
}
```

A `drafts` list accepts one to six trusted programs and defaults to local execution. Do not combine it with `draft_code` or `synthesis`. A model-backed Python solve with trusted examples can spend up to eight local variants on a generated draft before requesting another answer. Set `repair_budget=0` to disable that pass. Explicit `repair_budget` defaults to local execution. Set `local_only=false` only if provider access is intended.

### Understand the limits

| `limits` field | Enforcement |
|---|---|
| `max_requests` | Total attempted provider calls for this solve, including failures. Zero prevents dispatch. |
| `max_prompt_bytes` | Cumulative UTF-8 bytes of user and system message content sent across attempts. Excludes HTTP and JSON framing. |
| `max_output_tokens` | Sum of requested output ceilings, with no refunds. Remaining allowances below 128 cannot fund another attempt. |
| `max_context_bytes` | Selection budget for background text and named files. Separately supplied evidence, instructions, examples and diagnostics are subject to the full prompt limit. |
| `rates` | Optional map from exact `provider/model` IDs or `*` to `[input, output]` in USD per million tokens. No live rates are assumed. |
| `max_estimated_usd` | Optional planning ceiling requiring `rates`. Refuse unpriced requests. Estimate input using message bytes plus 64 tokens of framing and reserve the planned output allowance. Reconcile when complete usage counters arrive. |

The price projection cannot enforce the provider's invoice. Tokenization, provider-specific fees, cached input, reasoning charges and discounts may differ. `reported_cost_usd` uses the supplied rates and reported counts. It is null if any attempt lacks required usage or rate data. `projected_cost_usd` retains outstanding and unknown reservations where rates are available. `input_tokens` and `output_tokens` sum only observed counts. Check `usage_missing` before comparing totals.

Call `orion_usage` on the same Intelligence MCP process for aggregate counters over its last 128 completed adaptive solves. The summary retains no prompts, source or model IDs. `compact=true` shortens plan and attempt metadata while keeping the answer, selected code, evidence verdict and holdout. `run_redteam` also accepts `limits` and `efficiency`. Passing either returns JSON with `report` and `usage`. Legacy calls continue returning text. Budgets do not span separate MCP calls, the host model, Fusion, training or other tools.

### Optional reuse and evidence quality

For repeated model-generated program tasks with `expected_outputs`, opt into `reuse_verified=true`. The current process keeps up to 24 generated programs for ten minutes. A digest covers the task, public examples, original context, mode and public options. A hit replays the program with current checks. No prior holdout result is used to select an answer. The cache is off by default. Do not enable it for sensitive generated code or across unrelated users sharing a server.

Orion ranks background lines using task terms, constraints, structure and nearby code. File selection accepts up to 64 explicit local files and 2 MB of raw text in total. Supply smaller excerpts for larger files. A compressed prompt can omit important context. Use `context_selection` to inspect how much was retained. For local source analysis, `sources` produces exact excerpts and conflict flags. Model-backed analysis also flags unknown citations, unsupported numbers, possible negation changes and one-sided conflicts. These are heuristic checks.

Model-backed calls can include the task, attached excerpts, short **public** examples, draft code and public diagnostics. Use `local_only=true` for private Orion work. It controls this tool's provider dispatch. It does not isolate executed code or control the Antigravity host or separate external tools.

Run `python -B scripts/benchmark_orion_v12.py --profile balanced` to measure the scripted local fixture. Use `--profile economy --cache` for repeated tasks or `--profile v11 --root "/path/to/V11"` with a separate baseline. The fixture measures prompt bytes and requested output ceilings. It does not measure actual bills or judge real model quality.


## Local reasoning and search in 11.0

The five additional tools run without model calls. Standard model-backed workflows retain the configured providers. Explicitly set `local_only=true` in `adaptive_solve` to disable all provider calls, including fallbacks. Supplying `challenge`, `sources` or `repair_budget` enables that setting by default. If you explicitly set `local_only=false`, task text, context, excerpts, generated programs and public failure data can reach your configured services. Local execution still requires trusted programs, test harnesses and toolchains.

| Tool | Purpose and limits |
|---|---|
| `repair_program` | Search up to 96 structural edits of a trusted Python stdin/stdout draft. Supply `draft_code` and either `expected_outputs` or a `challenge`. Output includes changed lines, the selected program and evidence. |
| `challenge_cases` | Compute exact expected outputs for `kind` plus an `inputs` list, or provide `kind`, `count` and `seed` to generate cases. C++20 and Rust must agree on the entire batch. |
| `synthesize_program` | Infer an integer formula from `expected_outputs` and emit runnable Python. One to four inputs per row and a single output, up to 64 examples per split. Optional `holdout_outputs` score the frozen expression. |
| `solve_constraints` | Maximize integer weights over at most 20 named Boolean options. Each clause is an OR. All clauses must hold. `!x` means x is off. Ties use the smallest bit mask in input order, first option at bit zero. |
| `research_evidence` | Rank exact lines from a supplied `sources` map for a `query`. Include `answer` to audit references. Source labels are plain data. The tool opens no files or URLs. |

### Repair, synthesis and evaluation

For example, pass this local request to `adaptive_solve`. The draft counts equal keys in what should be a strictly increasing subsequence.

```json
{
  "task": "Compute strict LIS length",
  "local_only": true,
  "draft_code": "import bisect\ninput()\nt=[]\nfor x in map(int,input().split()):\n i=bisect.bisect_right(t,x)\n t[i:i+1]=[x]\nprint(len(t))",
  "challenge": {"kind":"lis_length","seed":41,"count":8,"holdout_count":12},
  "repair_budget": 18
}
```

For a Python draft with trusted examples or an exact generator, `adaptive_solve` automatically tries up to 18 local variants before its normal fallback. Native challenges default to 24 variants for Python. Set `repair_budget=0` to skip edits. A line trace ranks locations by how often they occur on failing versus passing cases. The search tests up to three edits together, keeps distinct output patterns, and replays the entire public suite before replacing a draft. A failed or incomplete holdout keeps the overall verdict unverified. The holdout never guides a retry. Explicit holdouts replace generated ones. Use cases that are genuinely independent, and keep holdouts out of prompts and attached files.

For synthesis without a draft, use `synthesize_program` with the following arguments, or add `"synthesis": {}` to a matching `adaptive_solve` request with a task.

```json
{
  "expected_outputs": {"2 1":"1","4 9":"5","0 0":"0","-9 2":"11"},
  "holdout_outputs": {"20 -10":"30","-5 -7":"2"}
}
```

Synthesis enumerates formulas by expression size using inputs, constants -1 through 2, arithmetic, absolute value, min, max, GCD and bitwise operators. It merges observationally equivalent expressions on examples and unlabeled probes. If equally small hypotheses disagree, `disagreement` supplies a distinguishing input. A finite match does not prove the intended general rule. The default budget is 60,000 expressions and 30,000 distinct signatures. No caller text is executed as part of formula construction.

### Native contracts

Builds use `g++` or `clang++` with C++20 and `rustc` with the 2021 edition, in a private temporary directory on first use. Both must be on the MCP server's PATH. A missing compiler, timeout, malformed response or disagreement prevents a checked result. Generated public and holdout cases use separate deterministic streams. Each split is capped at 128 cases. All vertices and ranges start at zero. Values have magnitude at most 1,000,000,000.

| Kind | Input and output | Independent implementations |
|---|---|---|
| `lis_length` | n up to 256 and n values. Print the strict subsequence length. | Binary search on tails and quadratic DP |
| `knapsack01` | n up to 18, capacity up to 512, then n weight/value pairs. Weights 0 through 512. Print maximum value. | Descending DP and exhaustive subsets |
| `shortest_paths` | n up to 64, m up to 256, source, then m directed edges u v w with nonnegative weights. Print all distances on one line, -1 for unreachable. | Dijkstra and Bellman–Ford |
| `matching` | Left and right sizes up to 32, edge count up to 256, then endpoint pairs. Print maximum matching size. | Augmenting paths and unit-capacity max flow |
| `range_add_sum` | Initially zero, n and q up to 256. `0 l r x` adds x over [l,r). `1 l r` prints the sum on its own line. Require at least one query. | Dual Fenwick trees and direct simulation |

For constrained decisions, `solve_constraints` accepts `{"weights":{"fast":8,"exact":13,"cache":-2},"clauses":[["!fast","!exact"],["!exact","cache"]]}`. C++ propagates forced choices and prunes by an objective upper bound. Rust checks all assignments in Gray code order. Python independently checks the winning objective and returns the satisfied literals for each clause.

### Research and reproducibility

With `sources`, local analysis returns ranked excerpts with line numbers, hashes and potential conflicts. Retrieval uses BM25, query coverage, source diversity and an overlap penalty. With explicit provider access, conflicting sources can trigger independent analyses within `max_rounds`. The final selector penalizes invalid citation IDs, missing citations and unsupported numbers. These checks cannot establish semantic support. Analysis stays unverified.

Run `python -B scripts/benchmark_orion_v11.py --seed 813724 --public 8 --hidden 12 --budget 18` for a reproducible comparison of unchanged drafts, single edits and adaptive repairs. The ten handwritten fixtures include a working control and a greedy algorithm that needs a redesign. Both search arms have the same variant ceiling. The benchmark measures these repair tasks only. It does not measure the underlying models or a frontier leaderboard.

## Start a task

Call `adaptive_solve` with a task and an optional `kind` of `auto`, `analysis` or `code`. Simple questions use one panel request. For harder questions, independent proposals and a final comparison share a time and call budget. Analysis results carry `verified=false`. Supply `file_paths` and an optional `repo_path` to ground the work. The index adds nearby imports and callers and reports measured coverage when a coverage.py `coverage.json` is present. Sources and selected repository metadata can reach the configured providers. No automatic web search takes place.

This local example exercises the verifier without a model call. Pass the following arguments to `metacog_verify_sandbox`.

```json
{
  "language": "python",
  "code": "input()\nprint(sum(map(int,input().split())))",
  "fuzz": {"kind": "array_sum", "seed": 42, "count": 16}
}
```

For iterative repair, supply the code as `draft_code` to `adaptive_solve` with `kind="code"` and a task. Orion tests the draft first, returns counterexamples to the next attempt, switches designs on repeated failures and reports the SHA-256 of the selected artifact. When a new coding task has no oracle, the planner can ask an independent slot for small example inputs and outputs. Those examples remain advisory even when they pass. The planner learns only from externally checked strategy outcomes. A passing result describes only the checks that ran.

- Use `expected_outputs` to map exact stdin strings to trusted stdout, or supply a same-language `reference_code` with `diff_inputs`. Output checks ignore leading and trailing whitespace.
- Seeded generators accept `integer`, `int_array`, `points`, `array_sum` and `rectangle`. Arrays and points start with a count. The rectangle contract takes four unordered integer point pairs and returns 1 or 0. It cross-checks equal diagonals with perpendicular sides. The first three formats need an external oracle for correctness.
- `deep_debate_audit` accepts trusted cases. It replays model-suggested inputs on single-file programs and lets the judge order observed failures by ID. A proposed root cause remains a hypothesis. Without trusted cases, suggestions stay unverified.
- Generated TEX suites must reject a broken candidate before their results count. Orion runs each matrix cell in a separate directory with a reduced environment.
- Only run trusted programs, harnesses and evaluation commands. The verifier uses temporary working directories and timeouts. It does not provide OS-level isolation. Use a disposable restricted environment for untrusted code.

## Blind local comparisons

Hard tasks can launch independent strategies in parallel within the same call budget. When a coding task has a trusted check and at least three attempts, Orion can try two designs at once and reserve a repair call. A passing draft still short-circuits search.

Use *compare_solutions* to compare trusted programs or recorded answers without any provider calls. Supply a candidate, a mapping of hidden inputs to expected outputs and up to four named challengers. The following is a synthetic example.

```json
{
  "candidate": {"code": "print(int(input()) + 1)", "language": "python"},
  "holdout_outputs": {"2": "3", "-1": "0"},
  "challengers": {"previous": {"outputs": {"2": "3", "-1": "1"}}}
}
```

The result reports wins and losses from the candidate’s perspective, both-pass and both-fail ties, plus SHA-256 hashes of the inputs with expected answers and each submitted artifact. Recorded outputs must cover every case. A failed build or execution timeout makes the pair inconclusive. Use fresh cases for each evaluation. Labels are supplied by the caller and do not establish model provenance.

For *adaptive_solve*, add *holdout_outputs* and optional *challengers* alongside ordinary *expected_outputs*. Only ordinary cases guide repair. Hidden cases are checked once after selection, excluded from prompts and strategy updates. The overall verdict requires passing the search checks and the holdout. Keep private cases out of attached files and task text.

## Background requests and routing

The new native, synthesis and repair tools, `adaptive_solve`, `compare_solutions`, `evolve_step`, `tex_cross_eval`, `hyperion_solve`, `deep_debate_audit` and `run_redteam` panels of six or more slots return a job ID by default. Call `orion_job_status` on the **same MCP server** with that `job_id` until the state is `completed`, `failed` or `cancelled`. Set `cancel=true` to withdraw queued work. Results live in the server process, with bounded retention. Set `background=false` to use the synchronous interface. Restart existing MCP connections after upgrading.

Each request reuses the configured primary, active models, critics, routes and reserves. Multi-candidate jobs in auto mode use the commander pool when it can provide more independent slots than the scout pool. Explicit mode selections take precedence. `bandit_sync_routing` previews measured rankings without editing `mode_models.json`. A single panel has a 75-second ceiling and can finish after 35 seconds when 60% of slots have answered. Multi-stage jobs may take longer. The transport uses a shared HTTP pool when urllib3 is available.

## Comparing solver changes

Evolution commands now run as executable arguments. The runner expands file paths after parsing quotes. Put pipelines, redirection and other shell logic in a trusted script and pass its path to the runner.

Provide a trusted `eval_cmd` to `evolve_init`. Print one line such as `ORION_EVAL_JSON:{"valid":true,"score":17,"case_scores":{"101":5,"102":4,"103":8},"iterations":1234}`. Include numeric measurements such as `function_ms`, `cache_misses` or `throughput`, or use `profile_cmd` to capture profiler output. The next proposal sees these measurements and any large stack frames reported by the compiler.

- For lossless refactors, use `parity_cmd` with a fixed iteration count. Its stdout must be a nonempty deterministic fingerprint. Commands support `{bin}` and `{src}`.
- Promotion requires a valid higher aggregate, different artifact, identical seed IDs, and median gain above `min_median_gain`. Three or four pairs require unanimous improvement. Five or more use a one-sided sign test at 0.05 with ties counted against promotion. This is a screening rule. Confirm gains on unseen data using `holdout_eval_cmd`.
- Existing archives without per-seed data need an evaluator that returns `case_scores` to refresh the baseline. The AHC039 evaluator now does so. New runs can explicitly opt into aggregate-only comparison with `paired=false`. Do not reuse run IDs.

## Local verification

The VINCE V8 verification package is version 12.0.0. Its workflows are `/intelligence`, `/titan`, `/titan-max`, `/titan-gpu`, `/redteam`, `/mutate`, `/diff-audit`, `/heal` and `/ship`. After installation, use `/reload-skills` and inspect `/hooks` in a supporting client. The intelligence stop hook requires a Fusion receipt. The max and GPU modes require a critic receipt.

```bash
python -m pytest -q
python scripts/check_orion_mcp.py
titan-mutate --root . titan_verify/orion_routing.py --tests tests/test_orion_routing.py --count 25 --timeout 15
titan-check . --no-cloud
```

---

<!-- ORION_V9_START -->
## Setup Studio V9 for Windows and Linux

Browser-based **Orion V9 Setup Studio (`orion`)**, **compulsory Kaggle API token setup**, **70+ built-in & Custom AI providers**, strict **`$0` free-tier model discovery**, live **`orion-redteam` MCP** with **automatic `#11+` failover**, standalone **Claude Code UI BetterGravity plugin**, and native **Windows 10/11 + Linux** installers.

## What's New
- **Compulsory Kaggle Token Setup (Top of Web Studio):** Accepts modern API tokens, pasted `kaggle.json`, or direct `Upload kaggle.json`; verifies live against the Kaggle API and saves locally to `~/.kaggle/` + `~/.titan-verify/.env`.
- **Orion V9 Setup Studio (`http://127.0.0.1:50889`):** 70+ providers with logos, live auth verification, automatic `Env Locked` detection, **`+ Add Custom Provider`** (any OpenAI/Anthropic Base URL), and benchmark-ranked `$0` model discovery.
- **Live `orion-redteam` MCP + `#11+` Failover:** Runs parallel adversarial reviews across your top 10 accessible models in **Fable 5.2 (`@intelligence`)** and **Opus 5.5 (`@titan-max`)**, auto-swapping failed or rate-limited models to standby `#11+`.
- **Standalone Claude Code UI Plugin (`plugins/claude-code-ui/`):** Dark UI, centered prompt bar, silent model dropdown, and Gemini 4 Hydrogen effort switcher.
- **Persistent Mode Bridge (`127.0.0.1:50888`):** Auto-starts on login via `systemd --user` (Linux) or a silent Startup `.vbs` launcher (Windows).

## Quick Install

### Windows 10/11 (PowerShell — requires Python 3.10+ on PATH)
```powershell
git clone https://github.com/Happyverma-create/titan-verify.git
cd titan-verify
powershell -ExecutionPolicy Bypass -File .\install-orion-v9.ps1
```
- Plugin only (Windows): `powershell -ExecutionPolicy Bypass -File .\scripts\install-claude-code-plugin.ps1`

### Linux (Bash)
```bash
git clone https://github.com/Happyverma-create/titan-verify.git
cd titan-verify
bash install-orion-v9.sh
```
- Plugin only (Linux): `bash scripts/install-claude-code-plugin.sh`

### Required First Step
1. Open the Setup Studio (launches automatically or run `orion`).
2. Paste your **compulsory Kaggle API token** (from `https://www.kaggle.com/settings/api`) or upload `kaggle.json` and click **Verify & Save Kaggle Token**.
3. Add any free/personal LLM provider keys (OpenRouter, Gemini, NVIDIA NIM, Groq, Mistral, Requesty, Ollama, or **+ Add Custom Provider**) and restart Antigravity.

## `orion` CLI (Windows & Linux)
- `orion` — Open Orion V9 Setup Studio (`http://127.0.0.1:50889`)
- `orion status` — Check bridge, Web Studio, and Kaggle status
- `orion redteam` — View active 10-model Red-Team pool & `#11+` standby queue
- `orion stop` — Stop the local Web Studio server

## Tiers
| UI Model | Mode Tag | Active Models | Protocol |
| --- | --- | --- | --- |
| **Fable 5.2** | `@intelligence` | Up to 10 (Red-Team + `#11+` failover) | Full fusion, `orion-redteam`, Arbiter + $0 media studio |
| **Opus 5.5** | `@titan-max` | Up to 10 (Red-Team + `#11+` failover) | Deep TDD, `orion-redteam`, critic cascade + keyframe checks |
| **Sonnet 5.5** | `@titan-gpu` | Up to 3 (1 Primary + 2 Critics) | Fast balanced ensemble + ZeroGPU/local video |
| **Haiku 5.5** | `@titan` | 1 Direct (No Red-Team) | Fast local TDD & drafts |
| **Hydrogen 4** | *(Base)* | 1 Direct (No Red-Team) | Direct Gemini 4 Hydrogen |

---
<!-- ORION_V9_END -->

## Plugin installation

Antigravity enhancement stack with a standalone **Claude Code UI BetterGravity plugin**, persistent `systemd` model/effort bridge, tiered verification modes, and a $0 media MCP studio.

## Included
- **Claude Code UI Plugin (`plugins/claude-code-ui/`):** Dark UI, centered prompt bar, silent model dropdown, and native Gemini 4 Hydrogen effort control (`Low`/`Medium`/`High`/`Max`).
- **Mode Bridge (`antigravity_ui/titan_mode_bridge.py`):** Syncs **Fable 5.2** (`@intelligence`), **Opus 5.5** (`@titan-max`), **Sonnet 5.5** (`@titan-gpu`), **Haiku 5.5** (`@titan`), and **Hydrogen 4** (Base) to `~/.gemini/GEMINI.md`.
- **Free Media MCP Stack:** Hugging Face ZeroGPU (`gr1_z_image_turbo_generate`, `dynamic_space`), local `kinocut`/`ffmpeg-studio` editing, and `extra-media` (`render_local_card`, `render_local_video_clip`, `pollinations_draft_image`).

## Install
- **Claude Code UI plugin only:** `bash scripts/install-claude-code-plugin.sh`
- **Full Orion V9 stack:** `bash install.sh` (then paste a free HF Read token into `~/.gemini/config/mcp_config.json`)
