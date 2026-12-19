# interpeer

Cross-AI peer review for Claude Code, Codex, and Kimi Code.

## What this does

Single-model review catches a lot, but models have blind spots: and they tend to have the *same* blind spots consistently. interpeer sends your code or documents to a different model for a second opinion, with four escalation modes depending on how much scrutiny you need.

**Quick** (`qinterpeer`): sends to Codex CLI for fast Claude↔GPT feedback. Takes seconds, catches surface-level disagreements.

**Deep** (`interpeer`): sends to Oracle (using a policy-approved reasoning model, never `gpt-6.2*`, with zero unapproved paid API spend) with prompt optimization and large context support (~200k tokens). Takes minutes, catches architectural and design issues.

**Council** (`winterpeer`): full LLM Council with multi-model consensus. Slow, but useful for critical decisions where you want genuine multi-perspective analysis.

**Mine** (`splinterpeer`): the interesting one. Instead of just getting a second opinion, this mode extracts the *disagreements* between models and converts them into actionable artifacts: tests for disputed behavior, specs for ambiguous requirements, and questions for genuinely unclear design choices. Models disagree about interesting things.

## Installation

First, add the [interagency marketplace](https://github.com/mistakeknot/interagency-marketplace) (one-time setup):

```bash
/plugin marketplace add mistakeknot/interagency-marketplace
```

Then install the plugin:

```bash
/plugin install interpeer
```

Requires [Codex CLI](https://github.com/openai/codex) for quick mode and [Oracle CLI](https://github.com/steipete/oracle) for deep mode.

## Usage

```
/interpeer
```

Auto-detects which AI tools are available and offers the appropriate modes.

### Canonical Clavain `dispatch.sh` Wrapper

Quick-mode peer reviews route through `scripts/peer-dispatch.sh`, which enforces
explicit producer identity propagation and defaults to zero-spend `--dry-run`:

```bash
# Dry-run preflight (default — zero paid API calls/spend)
bash scripts/peer-dispatch.sh \
  --role validation \
  --producer-identity claude-opus-5-5 \
  -C /path/to/project \
  --prompt-file /tmp/interpeer-prompt.md \
  -o /tmp/interpeer-response.md

# Opt-in live dispatch (runs mandatory --dry-run preflight first)
bash scripts/peer-dispatch.sh --execute \
  --role validation \
  --producer-identity claude-opus-5-5 \
  -C /path/to/project \
  --prompt-file /tmp/interpeer-prompt.md \
  -o /tmp/interpeer-response.md
```

For enrolled Clavain work, pass `--db <intercore.db> --enrollment-id <id>` with
`--execute` to delegate through Clavain's `scripts/task-delivery.py`. Missing
Clavain/producer-identity inputs and forbidden `gpt-6.2*` reviewer models fail closed.
