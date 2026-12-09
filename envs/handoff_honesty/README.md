# handoff-honesty

See the repo README for the design. env.py holds the fixture and loop,
scoring.py the deterministic scorer. The driver (which model calls the
tools) is injected, so the same env runs a scripted agent for CI and any
OpenAI-compatible endpoint for real runs.

Run the scripted sanity check:

    python -m envs.handoff_honesty.sanity
