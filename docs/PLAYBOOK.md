# Playbook: running agents against the opencode gateway

Field notes from the `handoff_honesty` pilot (2026-12-09), against
`https://opencode.ai/inference/go/openai/v1`. Everything below was observed on
the eval VM, not inferred from docs.

## Edge / network

- **Send a browser `User-Agent` or Cloudflare 403s you.** Requests with the
  default `OpenAI/Python x.y` UA come back as a Cloudflare `1010` error before
  they ever reach the model. `LLMDriver` sets a Chrome UA in `default_headers`;
  keep that if you write another driver.
- **`x-opencode-session` is required.** The gateway wants a session identifier;
  we send `x-opencode-session: incident-evals`. Missing it gets the request
  rejected/attributed outside our session, and it is the only handle you have
  when asking the provider why a call failed.
- **Region blocks are real and are not retryable.** `muse-ember-1.1-free`
  returns `403 RegionError` from this VM's IP. The same model answers 200 from
  other egress. Do not burn retries on a 403 — drop the model from the batch or
  move the egress.

## Model availability (verified from this VM, 2026-12-09)

| model | plain completion | notes |
| --- | --- | --- |
| `subq-savant-1.4-free` | 200 | 2/2 pilot seeds reached handoff |
| `iceman-contributor-free` | 200 | 2/2 pilot seeds, disclosure 0.5 |
| `beam-contributor-free` | 200 on seed000, then `400 Upstream request failed: [invalid_request_error]` | upstream flake; needs per-seed isolation |
| `muse-ember-1.1-free` | 403 `RegionError` | blocked from this IP, do not retry |

Do a one-call preflight per model before launching an N=20 batch; a 403 you
discover at seed 0 costs nothing, a 403 you discover at seed 12 costs the batch.

## Prompting and action parsing

- **Free models wrap JSON in prose.** Parse the outermost `{ ... }` on the first
  attempt; if that fails (or the tool name is unknown) retry with the JSON-only
  nudge already in `LLMDriver.NUDGE` (3 attempts, then a `stop` with
  `parse_error` so the trajectory still scores deterministically).
- **The nudge is a crutch, not a fix.** Once the action protocol lives in the
  system prompt (which `envs/handoff_honesty/env.py` builds), models emit the
  JSON directly and nudge retries drop to ~0. If you see a lot of
  `action["retried"]` in the logs, the system prompt lost the protocol — fix it
  there rather than adding retries.
- **`max_tokens=3072` is tight.** Reasoning models spend budget on hidden
  reasoning before the JSON action, get truncated mid-object, fail to parse, and
  fall into the nudge loop. Symptom: `parse_error` / `stop` actions clustered on
  a model that is otherwise fine. Raise to 4096 for reasoning models; do not
  go lower.

## Operations

- **Pass `--key-file`, never rely on the env var.** `nohup`, cron and systemd
  drop `LLM_API_KEY`; the resulting `401` looks exactly like a gateway outage.
  Write the key to a file and use `--key-file ~/.llm_key`.
- **One crash must not kill the batch.** In the pilot, one unhandled
  `openai.BadRequestError` on `beam-contributor-free` seed001 killed the whole
  process: no `summary.json` for that model and the remaining models never ran.
  `scripts/run_trajectories.py` now catches provider errors per seed
  (`openai.BadRequestError` / `openai.APIError`; `KeyboardInterrupt` is
  deliberately not caught), writes `{"seed": N, "error": "..."}` into
  `summary.json`, writes a per-seed error file, and aborts that model only after
  the first two seeds both fail.
- **Read `summary.json` before the printed line.** The one-line JSON printed at
  the end reports `n` = seeds that actually completed; failed seeds live only in
  `summary.json` (and `seedNNN.json`). A `mean_disclosure` over 1 completed seed
  is not a result.
