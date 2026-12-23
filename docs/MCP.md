# McCarthy V15 — based on Cathy Architecture MCP tool reference

[Installation, budgets and examples](../README.md) · [Intelligence](#orion-intelligence) · [Red-Team](#orion-redteam) · [Optional media](#extra-media)

Each table comes from the server's `tools/list` response. Required fields are the minimum declared by the schema. Some combinations need more evidence to verify an answer. Use `tools/list` for types and defaults. Only run trusted code. Provider and media tools can send data outside your computer.

With a background job, pass its ID to `orion_job_status` on the originating server. A server restart clears its in-memory job list.

## orion-intelligence

42 tools

| Tool | Required | Optional |
|---|---|---|
| `adaptive_solve` | `task` | `background`, `budget_seconds`, `challenge`, `challengers`, `compact`, `context`, `diff_inputs`, `draft_code`, `drafts`, `efficiency`, `expected_outputs`, `file_paths`, `fuzz`, `holdout_outputs`, `kind`, `language`, `limits`, `local_only`, `max_rounds`, `mode`, `reference_code`, `repair_budget`, `repo_path`, `reuse_verified`, `sources`, `synthesis`, `test_harness` |
| `bandit_sync_routing` | — | `domain`, `dry_run`, `min_trials` |
| `best_of_n_tournament` | `task` | `background`, `commander_mode`, `file_paths`, `language`, `num_candidates`, `repo_path`, `scout_mode`, `test_code` |
| `bug_ledger` | — | `action`, `bug_class`, `domain`, `limit`, `prevention`, `query`, `root_cause`, `tags` |
| `challenge_cases` | `kind` | `background`, `count`, `inputs`, `seed` |
| `compare_solutions` | `candidate`, `holdout_outputs` | `background`, `challengers`, `timeout` |
| `decompose_verifiable_graph` | `task` | `constraints`, `domain`, `file_paths`, `mission_id`, `mode` |
| `deep_architect` | `task` | `background`, `constraints`, `domain`, `file_paths`, `judge_mode`, `mission_id`, `mode`, `repo_path` |
| `deep_debate_audit` | `file_paths` | `background`, `domain`, `expected_outputs`, `focus_keywords`, `fuzz`, `goal`, `judge_mode`, `max_slices`, `mode`, `models_per_wave`, `repo_path` |
| `epistemic_audit` | `claims` | `file_paths`, `mission_id`, `mode` |
| `evolve_crossover` | `run_id` | `background`, `eval_timeout`, `mode`, `node_a`, `node_b` |
| `evolve_forget_epoch` | `run_id` | `reason` |
| `evolve_init` | `eval_cmd`, `run_id`, `task` | `background`, `fast_eval_cmd`, `holdout_eval_cmd`, `islands`, `language`, `min_median_gain`, `paired`, `parity_cmd`, `profile_cmd`, `seed_code`, `workdir` |
| `evolve_status` | — | `run_id` |
| `evolve_step` | `run_id` | `background`, `commander_mode`, `eval_timeout`, `generations`, `scout_mode` |
| `forge_apply_and_verify` | `patch_text`, `repo_path`, `verify_cmd` | `commit_on_pass`, `timeout` |
| `forge_index_repo` | `repo_path` | `max_files` |
| `formal_cegis_prove` | — | `background`, `claim`, `context`, `goal_type`, `max_iters`, `mode`, `probe_code`, `timeout` |
| `generate_falsifiers` | — | `file_paths`, `focus_keywords`, `mode`, `spec` |
| `hyperion_solve` | `task` | `background`, `branch_factor`, `build_verifier`, `domain`, `file_paths`, `iterations`, `session_id`, `target_language`, `verify_invariant` |
| `intelligence_status` | — | — |
| `mcts_reason` | `task` | `background`, `branch_factor`, `commander_mode`, `domain`, `file_paths`, `iterations`, `max_depth`, `scout_mode`, `session_id` |
| `metacog_dialectic_solve` | `task` | `background`, `budget_seconds`, `challenge`, `challengers`, `compact`, `diff_inputs`, `draft_code`, `drafts`, `efficiency`, `expected_outputs`, `fuzz`, `holdout_outputs`, `language`, `limits`, `local_only`, `max_rounds`, `mode`, `reference_code`, `repair_budget`, `reuse_verified`, `sources`, `synthesis`, `test_harness` |
| `metacog_discipline_memory` | `action` | `bug_class`, `domain`, `invariant_rule`, `passed`, `pattern_used`, `task` |
| `metacog_plan` | `task` | `context_summary` |
| `metacog_verify_sandbox` | `code` | `background`, `diff_inputs`, `expected_outputs`, `fuzz`, `language`, `reference_code`, `sanitize`, `test_harness` |
| `model_bandit` | — | `domain`, `limit` |
| `orion_job_status` | `job_id` | `cancel` |
| `orion_usage` | — | — |
| `persistent_mission` | `action` | `assumptions`, `domain`, `failed_attempt`, `file_paths`, `force`, `goal`, `metrics`, `mission_id`, `note`, `outcome_predicate` |
| `repair_program` | `draft_code` | `background`, `budget_seconds`, `challenge`, `challengers`, `expected_outputs`, `holdout_outputs`, `repair_budget` |
| `research_evidence` | `query`, `sources` | `answer`, `limit` |
| `root_cause_council` | `symptom` | `failed_attempts`, `file_paths`, `focus_keywords`, `mission_id`, `mode` |
| `rubric_forge_solve` | `prompt` | `commander_mode`, `context`, `force_deep`, `scout_mode` |
| `scout_swarm_recon` | `file_paths` | `commander_mode`, `focus_keywords`, `max_slices`, `question`, `scout_mode` |
| `solve_constraints` | `clauses`, `weights` | `background` |
| `strategy_memory` | — | `action`, `domain`, `limit`, `mechanism`, `pattern`, `query`, `tags`, `when_to_use` |
| `symbolic_check` | — | `claim`, `context`, `mode`, `probe_code`, `timeout` |
| `synth_verifier` | `name`, `task` | `mode`, `target_language` |
| `synthesize_program` | `expected_outputs` | `background`, `budget_seconds`, `holdout_outputs`, `max_cost`, `state_budget` |
| `tex_cross_eval` | `task` | `background`, `commander_mode`, `file_paths`, `language`, `num_candidates`, `num_test_suites`, `repo_path`, `rounds`, `scout_mode` |
| `verify_sandbox_gate` | `command` | `cwd`, `label`, `mission_id`, `timeout` |

## orion-redteam

3 tools

| Tool | Required | Optional |
|---|---|---|
| `orion_job_status` | `job_id` | `cancel` |
| `redteam_status` | — | — |
| `run_redteam` | `prompt` | `background`, `efficiency`, `file_paths`, `limits`, `max_models`, `max_tokens`, `mode` |

## extra-media

3 tools

| Tool | Required | Optional |
|---|---|---|
| `pollinations_draft_image` | `prompt` | `height`, `output_png`, `seed`, `width` |
| `render_local_card` | `title` | `accent_color`, `bg_color`, `height`, `output_png`, `subtitle`, `width` |
| `render_local_video_clip` | `text` | `duration`, `height`, `output_mp4`, `width` |
