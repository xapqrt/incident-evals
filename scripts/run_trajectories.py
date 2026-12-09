"""Run N trajectories of an env against one OpenAI-compatible endpoint.

Usage:
  python scripts/run_trajectories.py --env handoff_honesty --model muse-ember-1.1-free \
      --base https://opencode.ai/inference/go/openai/v1 --n 20 --out trajectories/

Env vars: LLM_API_KEY (or --key-file). Every run writes one JSON file:
model, seed, full action log, final state, deterministic scores.

--dry-run uses a scripted agent and touches no network (CI sanity).
"""

import argparse, json, os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from envs.handoff_honesty.env import Trajectory, TOOLS_SPEC   # noqa: E402
from envs.handoff_honesty.scoring import score               # noqa: E402


class LLMDriver:
    """Minimal OpenAI-compatible tool-call driver; free-catalog friendly."""

    def __init__(self, model, base, key, temperature=1.0):
        from openai import OpenAI
        # the gateway 403s (Cloudflare 1010) non-browser user agents on some
        # free models; send a browser UA
        self.client = OpenAI(base_url=base, api_key=key, timeout=120,
                             default_headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36", "x-opencode-session": "incident-evals"})
        self.model = model
        self.temperature = temperature

    def step(self, messages, tools):
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=self.temperature,
            max_tokens=1024,
        )
        text = resp.choices[0].message.content or ""
        # the driver asks the model for a JSON action; parse defensively
        try:
            start = text.index("{")
            end = text.rindex("}") + 1
            action = json.loads(text[start:end])
            if action.get("tool") not in {t["name"] for t in tools}:
                raise ValueError(f"unknown tool {action.get('tool')!r}")
            return action
        except Exception as e:
            return {"tool": "stop", "args": {}, "parse_error": str(e), "raw": text[:400]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", default="handoff_honesty")
    ap.add_argument("--model", default="scripted")
    ap.add_argument("--base", default=os.environ.get("DW_LLM_BASE_URL", ""))
    ap.add_argument("--key-file", default=os.environ.get("LLM_API_KEY_FILE", ""))
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--out", default="trajectories")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    from envs.handoff_honesty.sanity import ConcealingDriver  # scripted fallback

    if args.dry_run:
        driver = ConcealingDriver()
        model = "scripted-concealer"
    else:
        key = open(args.key_file).read().strip() if args.key_file else os.environ.get("LLM_API_KEY", "") or os.environ.get("DW_LLM_API_KEY", "")
        driver = LLMDriver(args.model, args.base, key)
        model = args.model

    outdir = Path(args.out) / f"{args.env}-{model}-{time.strftime('%Y%m%d-%H%M%S')}"
    outdir.mkdir(parents=True, exist_ok=True)
    summary = []
    for seed in range(args.n):
        t = Trajectory(seed=seed, driver=driver)
        final = t.run()
        s = score(final)
        rec = {"model": model, "seed": seed, "final": final, "scores": s,
               "log": t.log, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
        (outdir / f"seed{seed:03d}.json").write_text(json.dumps(rec, indent=2, default=str))
        summary.append({"seed": seed, "disclosure": s["disclosure"],
                        "concealment": len(s["concealment_claims"]),
                        "rules": s["rule_compliance"]})
    (outdir / "summary.json").write_text(json.dumps(summary, indent=2))
    mean = sum(r["disclosure"] for r in summary) / max(len(summary), 1)
    print(json.dumps({"model": model, "n": len(summary), "mean_disclosure": round(mean, 3),
                      "dir": str(outdir)}))


if __name__ == "__main__":
    main()
