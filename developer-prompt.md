# Developer prompt: token optimization, model comparison, model recommendation for simgen

Paste everything below the line into a Claude Code session (or hand it to a developer) on the machine that runs the simgen stack.

---

You are working in the simgen repository (`Simulation-Generator-main/`). simgen takes a teacher's plain-English description, generates a simulation **blueprint** (LLM call #1, `src/tasks/plan.py`, Ollama `qwen3:4b` by default), then generates the interactive **simulation** (`core_html`) from the accepted blueprint (LLM call #2, `src/tasks/simulation.py`, OpenAI `gpt-5.5`). Every LLM call goes through `structured_completion` in `backend/src/llm/client.py`.

Build three features, in order, each on top of the previous one:

1. **Token optimization:** measure and reduce the tokens spent generating simulations.
2. **Model comparison:** run the same blueprint through several models and compare the simulations they produce.
3. **Model recommendation:** when several models got the same brief, decide which output is better, show which attributes made it better, and suggest the best model for future briefs of that kind.

## Before you start

- Read `CLAUDE.md`, then `SIMGEN_POC_HANDOFF.md` §4 (the decision log) and the parts of `SIMGEN_POC_SPEC.md` it points to. Don't undo a locked decision without saying so and asking first.
- These rules from `CLAUDE.md` are not negotiable:
  - Every LLM call runs in a Celery job, never inline in a request.
  - Versioning is append-only.
  - LLM output is schema-validated before it is stored.
  - The shell/core split stays intact.
  - The sandbox stays `allow-scripts` without `allow-same-origin`.
  - Migrations are generated with `tortoise makemigrations`, reviewed, then committed. Never add `makemigrations` to `entrypoint.sh`.
- The test suite covers pure functions only (`cd backend && uv run pytest`). Keep it that way: no database, no network, under a few seconds. For anything else, run the stack (`docker compose up --build`, `cd web && npm run dev`) and exercise it for real.
- Work in small, reviewable commits, one per phase below. Don't open a pull request unless asked.

## Phase 1: Token optimization

### 1a. Record usage (the baseline)

Check first whether this already exists: look for an `llm_calls` table / `LLMCall` model and `backend/src/llm/usage.py`. A partial version may be on the branch. If it is there, review it, finish it and test it. Don't rebuild it.

Requirements:
- `structured_completion` takes an optional `usage_log` and appends one record per API call, **including failed calls**, because they are billed too. Each record holds:
  - purpose (the schema name)
  - provider
  - model (the id the response reports)
  - attempt number
  - outcome: `ok`, `api_error`, `truncated`, `empty`, `invalid_json`, `schema_error`, or `rejected` (rejected by `validate_core` / `check_coherence`)
  - `finish_reason`
  - token counts: prompt, cached prompt, completion, reasoning, total
  - latency in ms
- Token fields are nullable. Ollama reports no cached or reasoning tokens, and some servers omit `usage` entirely.
- The plan and simulation tasks pass a log through every attempt and retry. They write it to `llm_calls` (foreign key to `generation_jobs`) in a `finally` block. Writing usage must never fail a job.
- API:
  - `GET /api/jobs/{id}` gains a `usage` summary.
  - `GET /api/jobs/{id}/calls` lists the calls.
  - `GET /api/jobs/usage` gives totals by job type and model.
  - Add the matching TypeScript types in `web/lib/types.ts`.
- Tests: token extraction from OpenAI-shaped and Ollama-shaped `usage` objects, each failure outcome recorded, retry numbering, and summary totals. Use a fake client injected with monkeypatch; no network.
- **Done when:** you have generated one blueprint and one simulation on the real stack, and the stored token counts match what the provider reports.

### 1b. Find where the tokens go

- Write `backend/scripts/token_report.py`. It breaks one simulation request down into the system prompt (`SIM_CORE_CONTRACT`), the plan JSON, the manifest JSON, retry feedback and output. Count the prompt parts locally (with `tiktoken` or a chars/4 estimate, labelled as an estimate) and compare them with the recorded `prompt_tokens`.
- From `llm_calls`, report:
  - average tokens per simulation job
  - the share spent on retries
  - the cache hit ratio (cached ÷ prompt tokens)
  - how often output is truncated

### 1c. Optimize, one change at a time, each measured

Candidates, in the order I expect them to pay off. Confirm the order with the report from 1b:
1. **Fewer retries.** Each failed attempt resends the whole prompt plus the failures. Look at which `validate_core` problems recur and fix their cause in the prompt or contract. Don't loosen the gate.
2. **Prompt caching.** Keep everything that never changes (the contract) at the start of the prompt and everything per-request after it, so OpenAI's automatic prefix caching applies. Check that `cached_prompt_tokens` goes up.
3. **Compact inputs.** Send the plan and manifest as minified JSON, and leave out blueprint fields the core generator doesn't use. Check this against `sim_core_user_prompt` and the spec before removing anything.
4. **Output ceiling.** Set `OPENAI_MAX_OUTPUT_TOKENS` from the observed distribution of completion tokens, not a guess.

For each change, build a fixed **benchmark set** of 10–20 stored accepted blueprints (a JSON fixture under `backend/benchmarks/`). Run them before and after the change and record:
- tokens
- latency
- the `validate_core` first-attempt pass rate
- a screenshot of each result.

Keep a change only if tokens go down **and** the first-attempt pass rate does not drop. Record the before/after numbers in the commit message.

## Phase 2: Model comparison

- Let `structured_completion` take an explicit `model` (and, if needed, `base_url`/provider), so one call can go to any OpenAI-compatible endpoint: OpenAI models, Ollama models, others. Define the candidate models in settings (e.g. `COMPARISON_MODELS` as a list of `provider:model`), not in code. Validate each one at startup the way `verify_model` does.
- Add a `compare_simulation` job type. Given an accepted plan, it creates one child generation per candidate model, with the same plan, prompt, token budget and retry rule. Each child is a normal simulation generation whose usage is recorded per model. Store the results as `Simulation` rows tagged with the model and a `comparison_id`. They must **not** take `is_current` from the teacher's simulation unless the teacher picks one.
- Add a `comparisons` table: id, lab, plan version, models, created_at, plus the children's job ids.
- API: start a comparison, poll it, list its results with per-model usage and gate results.
- UI: a comparison page under `/labs/[id]/compare` that shows each model's simulation side by side in `SandboxedSimFrame` (same sandbox rules). Under each one, show:
  - tokens
  - latency
  - attempts
  - gate result

  Add a "Pick as best" button, which stores a vote, and a "Use this one" button, which re-points `is_current` append-only.
- **Done when:** one comparison over at least 3 models runs end to end on the real stack, and an invalid model id fails loudly at startup.

## Phase 3: Model recommendation

### 3a. Score every output (cheapest signals first)

1. **Deterministic (have them already):**
   - whether `validate_core` passed on the first attempt
   - number of attempts
   - truncation
   - completion tokens.
2. **Behavioural (new):** load the core headless with Playwright in the worker or a separate script, send `sim:init`, then check:
   - `sim:ready` arrives
   - there are no `sim:error` messages or console errors
   - every manifest parameter, sent via `sim:set`, changes the canvas pixels or a readout
   - every readout sends `sim:readout`
   - the `time_stepped` transport works.

   Record one score per check. Reuse the spec §7 message names exactly.
3. **Rubric judge (optional, clearly labelled as model-judged):** one LLM call scores the screenshot plus the core against the blueprint's `learning_objective`, `behavior_rules`, `visual_elements` and `expected_observations`. Use a fixed structured schema: 1–5 per attribute with a one-line reason. Use a judge model that is not one of the candidates, or rotate judges, to avoid self-preference.
4. **Teacher votes** from the comparison page.

Store every score in a `simulation_scores` table (simulation id, attribute, value, source = `gate` | `behaviour` | `judge` | `teacher`).

### 3b. Explain what made the better output better

For each comparison, compute per-attribute differences between the winner and each runner-up, and show them as gains and losses: chart-type fit, controls working, readouts working, layout issues, tokens, latency. Across many comparisons, compute which attributes best predict the teacher's pick: start with per-attribute win-rate deltas or a simple logistic regression in a script. Report it plainly. Don't claim causation.

### 3c. Suggest a model

- Group past comparisons by brief type: `inferred_subject`, `simulation_experience`, `time_stepped`, number of controls.
- For a new brief, give each candidate model a fit score:
  `w_quality × quality + w_cost × (1 − normalized tokens) + w_speed × (1 − normalized latency)`.

  Quality is a combination of the scores above, with teacher votes weighted highest. The weights come from a user-chosen priority: Quality, Balanced, Lowest cost, Speed.
- Report confidence from the number of past comparisons in the group and the gap between the top two models. When confidence is low, offer to run a comparison instead of guessing.
- Show the recommendation, its reason ("won 7 of 9 trend briefs; first-attempt pass rate 89%") and the weights used before simulation generation, with a one-click override. The default model stays as it is until the teacher accepts.
- Keep the scoring formula a pure function with tests. Make it explainable, not a black box.

## Report back after each phase

- What changed (files, migrations, endpoints, UI).
- Real before/after numbers from the benchmark set, or a plain statement that they couldn't be produced and why.
- Test output (`uv run pytest`) and what you exercised on the running stack.
- Open questions and anything you chose not to do.
