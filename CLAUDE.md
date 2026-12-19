# interpeer

Model-diversity layer — the canonical path for non-Claude perspectives across the Demarch stack.

## Overview

1 skill, 0 agents, 1 command, 0 hooks. Standalone plugin.

## Modes

- **quick** — Claude↔Codex second opinion (seconds)
- **deep** — Oracle/GPT analysis with prompt optimization (minutes). Supports API mode (`-e api`) when OPENAI_API_KEY is set, or browser mode via Oracle.
- **mine** — Disagreement extraction into tests, specs, and questions

## When to Use

- Quality gates produce P0/P1 findings on security-sensitive code → interpeer for model-diverse validation
- Flux-drive agents disagree → interpeer for an outside opinion
- Any time you want a genuinely different model's perspective

## Quick Commands

```bash
python3 -c "import json; json.load(open('.claude-plugin/plugin.json'))"  # Manifest check
ls skills/*/SKILL.md | wc -l  # Should be 1
bash -n scripts/peer-dispatch.sh
python3 -m pytest -q --ignore=tests/structural tests/
```

## Dispatch Wrapper (`scripts/peer-dispatch.sh`)

- Routes peer reviews through the canonical Clavain `scripts/dispatch.sh` (resolved via `--clavain-root`, `INTERPEER_CLAVAIN_ROOT`, or `~/.agents/skills/clavain`; fails closed `exit 2` if the resolved `realpath` lives under `/.claude/plugins/cache/` or `/plugins/cache/`) or `scripts/task-delivery.py` when `--enrollment-id` and `--db` are supplied (validating `--role` against `task-delivery.py`'s supported roles before preflight).
- Fails closed when `--producer-identity` is missing/invalid, when direct model/backend overrides (`-m`/`--model`/`--to`/`--tier`/`--*-unsafe`) are supplied, when `dispatch.sh` is missing/fails, when dry-run produces an empty plan, or when the resolved primary model OR any `fallback_chain` model in Clavain's routing policy matches excluded `gpt-6.2*` variants (`gpt-6.2`, `gpt6.2`, `gpt_6.2`, `gpt-6-2`).
- Defaults to `--dry-run` (zero paid API calls/spend); requires explicit `--execute` for live dispatch (which still runs the `--dry-run` + full-chain policy preflight first).

## Design Decisions (Do Not Re-Ask)

- Oracle requires DISPLAY=:99 and CHROME_PATH for browser mode; API mode (`-e api`) works without display
- Council mode removed — flux-drive + intersynth handles multi-agent consensus better
- Extracted from Clavain — cross-AI review is a separable concern
- Positioned as the model-diversity layer, not just a review tool
