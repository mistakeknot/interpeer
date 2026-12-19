#!/usr/bin/env bash
# interpeer canonical dispatcher — routes peer reviews through Clavain's
# scripts/dispatch.sh (or scripts/task-delivery.py when enrolled) with explicit
# producer identity propagation, fail-closed validation, full primary +
# fallback_chain excluded-model guards, plugin-cache rejection, and a
# zero-spend --dry-run default.
# Bash 3.2+ compatible (no heredocs inside command/process substitutions).

set -euo pipefail

usage() {
  cat <<'EOF'
Usage: peer-dispatch.sh [OPTIONS]

Route an interpeer cross-AI review through the canonical Clavain dispatch.sh
with mandatory explicit producer identity propagation.

Defaults to --dry-run (zero paid API calls/spend). Pass --execute explicitly
to invoke live dispatch after the mandatory --dry-run and full-chain policy
preflight succeeds.

Required:
  --producer-identity <ID>     Actual producer backend/model identity (or set
                               INTERPEER_PRODUCER_IDENTITY / PRODUCER_IDENTITY).
                               Never inferred from host env vars; fails closed if missing.
  One of:
    --prompt-file <FILE>       Readable non-empty prompt file
    --review-input <FILE>      Structured review input JSON (for build-review-packet.py)
    --review-packet <FILE>     Pre-built verified review packet file

Options:
  --role <NAME>                Review role: validation (default), cross-lab-review,
                               or plan-review (enrolled dispatch requires a role
                               supported by Clavain's task-delivery.py)
  --validator-relationship <R> Validator relationship (default: independent)
  -C, --cd <DIR>               Target project directory (default: current directory)
  -o, --output <FILE>          Output file path forwarded as -o to dispatch.sh
  --output-last-message <FILE> Alias for -o / --output
  --bead <ID>                  Bead ID for receipt attribution
  --policy <FILE>              Explicit routing.yaml path
  --context-file <FILE>        Structured decision context JSON path
  --review-head <SHA>          Exact 40-hex commit SHA for review round tracking
  --round-head <SHA>           Exact 40-hex commit SHA for round-limit tracking
  --name <LABEL>               Label for {name} in output path and tracking
  --clavain-root <DIR>         Explicit Clavain checkout root (or INTERPEER_CLAVAIN_ROOT;
                               defaults to canonical ~/.agents/skills/clavain symlink;
                               cached plugin paths under plugins/cache are refused)
  --enrollment-id <ID>         Enrolled delivery ID (requires --db; uses task-delivery.py)
  --db <FILE>                  Authoritative Intercore database (requires --enrollment-id)
  --dry-run                    Preflight only via dispatch.sh --dry-run (DEFAULT; zero spend)
  --execute                    Run mandatory --dry-run + policy preflight, then execute live
  -h, --help                   Show this help and exit

Policy invariants (fail-closed):
  - Producer identity is mandatory and always forwarded verbatim.
  - Direct model/backend override flags (-m/--model/--to/--engine/--tier/--*-unsafe)
    are refused; Clavain --role policy governs reviewer selection.
  - Primary AND full fallback_chain models resolved from Clavain routing policy
    plus dry-run model fields are checked; any excluded gpt-6.2* variant or
    empty/unreadable plan or policy is refused (exit 3).
  - Never uses cached plugin dispatchers under /.claude/plugins/cache/ or /plugins/cache/.
EOF
}

die_usage() {
  echo "Error: $*" >&2
  exit 2
}

die_env() {
  echo "Error: $*" >&2
  exit 1
}

die_policy() {
  echo "Error: $*" >&2
  exit 3
}

require_value() {
  local flag="$1"
  if [[ $# -lt 2 || -z "${2:-}" ]]; then
    die_usage "$flag requires a non-empty value"
  fi
}

PRODUCER_IDENTITY="${INTERPEER_PRODUCER_IDENTITY:-${PRODUCER_IDENTITY:-}}"
ROLE="validation"
VALIDATOR_RELATIONSHIP="independent"
PROJECT_DIR="$PWD"
PROMPT_FILE=""
REVIEW_INPUT=""
REVIEW_PACKET=""
OUTPUT=""
BEAD_ID=""
POLICY_FILE=""
CONTEXT_FILE=""
REVIEW_HEAD=""
ROUND_HEAD=""
NAME_LABEL=""
CLAVAIN_ROOT="${INTERPEER_CLAVAIN_ROOT:-}"
CLAVAIN_ROOT_SOURCE="INTERPEER_CLAVAIN_ROOT"
ENROLLMENT_ID=""
TASK_DB=""
MODE_DRY_RUN=false
MODE_EXECUTE=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --producer-identity)
      require_value "$1" "${2:-}"
      PRODUCER_IDENTITY="$2"
      shift 2
      ;;
    --producer-identity=*)
      require_value "--producer-identity" "${1#*=}"
      PRODUCER_IDENTITY="${1#*=}"
      shift
      ;;
    --role)
      require_value "$1" "${2:-}"
      ROLE="$2"
      shift 2
      ;;
    --role=*)
      require_value "--role" "${1#*=}"
      ROLE="${1#*=}"
      shift
      ;;
    --validator-relationship)
      require_value "$1" "${2:-}"
      VALIDATOR_RELATIONSHIP="$2"
      shift 2
      ;;
    --validator-relationship=*)
      require_value "--validator-relationship" "${1#*=}"
      VALIDATOR_RELATIONSHIP="${1#*=}"
      shift
      ;;
    -C|--cd)
      require_value "$1" "${2:-}"
      PROJECT_DIR="$2"
      shift 2
      ;;
    --cd=*)
      require_value "--cd" "${1#*=}"
      PROJECT_DIR="${1#*=}"
      shift
      ;;
    --prompt-file)
      require_value "$1" "${2:-}"
      PROMPT_FILE="$2"
      shift 2
      ;;
    --prompt-file=*)
      require_value "--prompt-file" "${1#*=}"
      PROMPT_FILE="${1#*=}"
      shift
      ;;
    --review-input)
      require_value "$1" "${2:-}"
      REVIEW_INPUT="$2"
      shift 2
      ;;
    --review-input=*)
      require_value "--review-input" "${1#*=}"
      REVIEW_INPUT="${1#*=}"
      shift
      ;;
    --review-packet)
      require_value "$1" "${2:-}"
      REVIEW_PACKET="$2"
      shift 2
      ;;
    --review-packet=*)
      require_value "--review-packet" "${1#*=}"
      REVIEW_PACKET="${1#*=}"
      shift
      ;;
    -o|--output|--output-last-message)
      require_value "$1" "${2:-}"
      OUTPUT="$2"
      shift 2
      ;;
    --output=*|--output-last-message=*)
      require_value "${1%%=*}" "${1#*=}"
      OUTPUT="${1#*=}"
      shift
      ;;
    --bead)
      require_value "$1" "${2:-}"
      BEAD_ID="$2"
      shift 2
      ;;
    --bead=*)
      require_value "--bead" "${1#*=}"
      BEAD_ID="${1#*=}"
      shift
      ;;
    --policy)
      require_value "$1" "${2:-}"
      POLICY_FILE="$2"
      shift 2
      ;;
    --policy=*)
      require_value "--policy" "${1#*=}"
      POLICY_FILE="${1#*=}"
      shift
      ;;
    --context-file)
      require_value "$1" "${2:-}"
      CONTEXT_FILE="$2"
      shift 2
      ;;
    --context-file=*)
      require_value "--context-file" "${1#*=}"
      CONTEXT_FILE="${1#*=}"
      shift
      ;;
    --review-head)
      require_value "$1" "${2:-}"
      REVIEW_HEAD="$2"
      shift 2
      ;;
    --review-head=*)
      require_value "--review-head" "${1#*=}"
      REVIEW_HEAD="${1#*=}"
      shift
      ;;
    --round-head)
      require_value "$1" "${2:-}"
      ROUND_HEAD="$2"
      shift 2
      ;;
    --round-head=*)
      require_value "--round-head" "${1#*=}"
      ROUND_HEAD="${1#*=}"
      shift
      ;;
    --name)
      require_value "$1" "${2:-}"
      NAME_LABEL="$2"
      shift 2
      ;;
    --name=*)
      require_value "--name" "${1#*=}"
      NAME_LABEL="${1#*=}"
      shift
      ;;
    --clavain-root)
      require_value "$1" "${2:-}"
      CLAVAIN_ROOT="$2"
      CLAVAIN_ROOT_SOURCE="--clavain-root"
      shift 2
      ;;
    --clavain-root=*)
      require_value "--clavain-root" "${1#*=}"
      CLAVAIN_ROOT="${1#*=}"
      CLAVAIN_ROOT_SOURCE="--clavain-root"
      shift
      ;;
    --enrollment-id)
      require_value "$1" "${2:-}"
      ENROLLMENT_ID="$2"
      shift 2
      ;;
    --enrollment-id=*)
      require_value "--enrollment-id" "${1#*=}"
      ENROLLMENT_ID="${1#*=}"
      shift
      ;;
    --db)
      require_value "$1" "${2:-}"
      TASK_DB="$2"
      shift 2
      ;;
    --db=*)
      require_value "--db" "${1#*=}"
      TASK_DB="${1#*=}"
      shift
      ;;
    --dry-run)
      MODE_DRY_RUN=true
      shift
      ;;
    --execute)
      MODE_EXECUTE=true
      shift
      ;;
    -m|-m*|--model|--model=*|--to|--to=*|--engine|--engine=*|--tier|--tier=*|--reasoning-effort|--reasoning-effort=*|--service-tier|--service-tier=*|--claude-unsafe|--kimi-unsafe)
      die_usage "flag '$1' is refused: interpeer routes strictly through Clavain --role policy and cannot override backend/model or enable unsafe passthrough"
      ;;
    *)
      die_usage "unknown or unsupported argument: $1"
      ;;
  esac
done

if [[ "$MODE_DRY_RUN" == true && "$MODE_EXECUTE" == true ]]; then
  die_usage "--dry-run and --execute are mutually exclusive"
fi

# Validate producer identity strictly (fail-closed, never inferred from host shell).
if [[ -z "$PRODUCER_IDENTITY" ]]; then
  die_usage "missing --producer-identity (or INTERPEER_PRODUCER_IDENTITY / PRODUCER_IDENTITY); set the actual producer backend/model identity"
fi
if [[ ! "$PRODUCER_IDENTITY" =~ ^[A-Za-z0-9][A-Za-z0-9._:/@-]*$ ]]; then
  die_usage "invalid --producer-identity '$PRODUCER_IDENTITY': must be a single model/backend identifier (no whitespace, control chars, or leading '-')"
fi

# Validate review role (exact case-sensitive allowlist).
case "$ROLE" in
  validation|cross-lab-review|plan-review) ;;
  *)
    die_usage "unsupported --role '$ROLE'; expected one of: validation, cross-lab-review, plan-review"
    ;;
esac

# Validate validator relationship.
if [[ ! "$VALIDATOR_RELATIONSHIP" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
  die_usage "invalid --validator-relationship '$VALIDATOR_RELATIONSHIP'"
fi

# Validate project directory.
[[ -d "$PROJECT_DIR" ]] || die_usage "target project directory does not exist: $PROJECT_DIR"

# Validate prompt / review-packet input (exactly one required).
input_count=0
[[ -n "$PROMPT_FILE" ]] && input_count=$((input_count + 1))
[[ -n "$REVIEW_INPUT" ]] && input_count=$((input_count + 1))
[[ -n "$REVIEW_PACKET" ]] && input_count=$((input_count + 1))
if [[ "$input_count" -ne 1 ]]; then
  die_usage "provide exactly one of --prompt-file, --review-input, or --review-packet"
fi

for input_file in "$PROMPT_FILE" "$REVIEW_INPUT" "$REVIEW_PACKET"; do
  if [[ -n "$input_file" ]]; then
    [[ -f "$input_file" && -r "$input_file" ]] || die_usage "input file is missing or unreadable: $input_file"
    [[ -s "$input_file" ]] || die_usage "input file is empty: $input_file"
  fi
done

# Validate optional output path.
if [[ -n "$OUTPUT" ]]; then
  [[ "$OUTPUT" != -* ]] || die_usage "invalid output path: $OUTPUT"
  output_dir="$(dirname "$OUTPUT")"
  [[ -d "$output_dir" ]] || die_usage "output parent directory does not exist: $output_dir"
fi

# Validate optional governed metadata flags.
if [[ -n "$BEAD_ID" && ! "$BEAD_ID" =~ ^[A-Za-z0-9_.:-]+$ ]]; then
  die_usage "invalid --bead '$BEAD_ID'"
fi
if [[ -n "$POLICY_FILE" && ( ! -f "$POLICY_FILE" || ! -r "$POLICY_FILE" ) ]]; then
  die_usage "policy file is missing or unreadable: $POLICY_FILE"
fi
if [[ -n "$CONTEXT_FILE" && ( ! -f "$CONTEXT_FILE" || ! -r "$CONTEXT_FILE" ) ]]; then
  die_usage "context file is missing or unreadable: $CONTEXT_FILE"
fi
if [[ -n "$REVIEW_HEAD" && ! "$REVIEW_HEAD" =~ ^[0-9a-f]{40}$ ]]; then
  die_usage "invalid --review-head '$REVIEW_HEAD': expected lowercase 40-hex commit SHA"
fi
if [[ -n "$ROUND_HEAD" && ! "$ROUND_HEAD" =~ ^[0-9a-f]{40}$ ]]; then
  die_usage "invalid --round-head '$ROUND_HEAD': expected lowercase 40-hex commit SHA"
fi
if [[ -n "$NAME_LABEL" && ! "$NAME_LABEL" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
  die_usage "invalid --name '$NAME_LABEL'"
fi

# Enrolled delivery requires both --enrollment-id and --db together.
if [[ -n "$ENROLLMENT_ID" || -n "$TASK_DB" ]]; then
  [[ -n "$ENROLLMENT_ID" && -n "$TASK_DB" ]] || die_usage "--enrollment-id and --db must be supplied together"
  [[ -f "$TASK_DB" && -r "$TASK_DB" ]] || die_usage "Intercore database path is missing or unreadable: $TASK_DB"
fi

resolve_realpath() {
  local target="$1"
  if command -v python3 >/dev/null 2>&1; then
    python3 -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$target" 2>/dev/null || true
  elif command -v realpath >/dev/null 2>&1; then
    realpath "$target" 2>/dev/null || true
  elif [[ -d "$target" ]]; then
    (cd -P -- "$target" 2>/dev/null && pwd -P) || true
  fi
}

# Reject any path inside /.claude/plugins/cache/ or /plugins/cache/ fail-closed (exit 2).
reject_cached_path() {
  local path_val="$1"
  local source_label="$2"
  case "$path_val" in
    .claude/plugins/cache|.claude/plugins/cache/*|plugins/cache|plugins/cache/*|*/.claude/plugins/cache|*/.claude/plugins/cache/*|*/plugins/cache|*/plugins/cache/*)
      die_usage "refusing cached Clavain plugin path ($source_label -> '$path_val'): never use cached dispatchers under plugins/cache; point to canonical Clavain checkout"
      ;;
  esac
}

# Resolve canonical Clavain checkout fail-closed (never allow plugin caches).
resolve_clavain_root() {
  local resolved=""
  if [[ -n "$CLAVAIN_ROOT" ]]; then
    reject_cached_path "$CLAVAIN_ROOT" "$CLAVAIN_ROOT_SOURCE"
    [[ -d "$CLAVAIN_ROOT" ]] || die_env "Clavain root does not exist: $CLAVAIN_ROOT"
    resolved="$(resolve_realpath "$CLAVAIN_ROOT")"
    [[ -n "$resolved" && -d "$resolved" ]] || die_env "failed to resolve Clavain root: $CLAVAIN_ROOT"
    reject_cached_path "$resolved" "$CLAVAIN_ROOT_SOURCE"
    CLAVAIN_ROOT="$resolved"
    return 0
  fi

  local link_path="${HOME}/.agents/skills/clavain"
  [[ -e "$link_path" ]] || die_env "canonical Clavain skill link not found at '$link_path'; set --clavain-root or install Clavain (never substitute cached dispatchers)"

  resolved="$(resolve_realpath "$link_path")"
  [[ -n "$resolved" && -d "$resolved" ]] || die_env "failed to resolve canonical Clavain link '$link_path'"
  reject_cached_path "$resolved" "$link_path"

  if [[ -f "$resolved/scripts/dispatch.sh" ]]; then
    CLAVAIN_ROOT="$resolved"
    return 0
  fi

  local parent_dir
  parent_dir="$(dirname "$resolved")"
  reject_cached_path "$parent_dir" "$link_path"
  if [[ -f "$parent_dir/scripts/dispatch.sh" ]]; then
    CLAVAIN_ROOT="$parent_dir"
    return 0
  fi

  die_env "Clavain scripts/dispatch.sh not found under '$resolved' or '$parent_dir'"
}

resolve_clavain_root
DISPATCH_SH="$CLAVAIN_ROOT/scripts/dispatch.sh"
[[ -f "$DISPATCH_SH" && -r "$DISPATCH_SH" && -s "$DISPATCH_SH" ]] || die_env "Clavain dispatcher missing, unreadable, or empty: $DISPATCH_SH"
dispatch_real="$(resolve_realpath "$DISPATCH_SH")"
[[ -n "$dispatch_real" ]] && reject_cached_path "$dispatch_real" "$DISPATCH_SH"

command -v python3 >/dev/null 2>&1 || die_env "python3 is required for interpeer preflight verification"

# Validate enrolled role against Clavain's task-delivery.py supported roles BEFORE preflight.
validate_enrolled_role() {
  local td_script="$1"
  local target_role="$2"
  local rc=0
  python3 - "$td_script" "$target_role" <<'PY' || rc=$?
import ast
import sys
from pathlib import Path

td_path = Path(sys.argv[1])
role = sys.argv[2]


def extract_roles(path: Path) -> set[str] | None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "ROLES":
                    try:
                        val = ast.literal_eval(node.value)
                    except Exception:
                        return None
                    if isinstance(val, (set, frozenset, list, tuple)):
                        items = {x for x in val if isinstance(x, str)}
                        if items:
                            return items
    return None


roles = extract_roles(td_path)
if roles is None:
    roles = {"validation", "cross-lab-review"}

if role not in roles:
    supported = ", ".join(sorted(roles))
    sys.stderr.write(
        f"Error: --role '{role}' is not supported by Clavain task-delivery.py "
        f"for enrolled dispatch (supported roles: {supported})\n"
    )
    sys.exit(2)
PY
  if [[ "$rc" -ne 0 ]]; then
    exit "$rc"
  fi
}

TASK_DELIVERY_PY=""
if [[ -n "$ENROLLMENT_ID" ]]; then
  TASK_DELIVERY_PY="$CLAVAIN_ROOT/scripts/task-delivery.py"
  [[ -f "$TASK_DELIVERY_PY" && -r "$TASK_DELIVERY_PY" && -s "$TASK_DELIVERY_PY" ]] || die_env "Clavain task-delivery.py missing, unreadable, or empty: $TASK_DELIVERY_PY"
  td_real="$(resolve_realpath "$TASK_DELIVERY_PY")"
  [[ -n "$td_real" ]] && reject_cached_path "$td_real" "$TASK_DELIVERY_PY"
  validate_enrolled_role "$TASK_DELIVERY_PY" "$ROLE"
fi

# Build canonical dispatch arguments with explicit producer identity propagation.
REVIEW_ARGS=(
  --producer-identity "$PRODUCER_IDENTITY"
  --validator-relationship "$VALIDATOR_RELATIONSHIP"
  -C "$PROJECT_DIR"
)
[[ -n "$PROMPT_FILE" ]] && REVIEW_ARGS+=(--prompt-file "$PROMPT_FILE")
[[ -n "$REVIEW_INPUT" ]] && REVIEW_ARGS+=(--review-input "$REVIEW_INPUT")
[[ -n "$REVIEW_PACKET" ]] && REVIEW_ARGS+=(--review-packet "$REVIEW_PACKET")
[[ -n "$OUTPUT" ]] && REVIEW_ARGS+=(-o "$OUTPUT")
[[ -n "$BEAD_ID" ]] && REVIEW_ARGS+=(--bead "$BEAD_ID")
[[ -n "$POLICY_FILE" ]] && REVIEW_ARGS+=(--policy "$POLICY_FILE")
[[ -n "$CONTEXT_FILE" ]] && REVIEW_ARGS+=(--context-file "$CONTEXT_FILE")
[[ -n "$REVIEW_HEAD" ]] && REVIEW_ARGS+=(--review-head "$REVIEW_HEAD")
[[ -n "$ROUND_HEAD" ]] && REVIEW_ARGS+=(--round-head "$ROUND_HEAD")
[[ -n "$NAME_LABEL" ]] && REVIEW_ARGS+=(--name "$NAME_LABEL")

# Inspect BOTH:
#   1. Dry-run preflight output (non-empty plan + tight model-field/flag scan
#      that ignores echoed prompt body prose while catching -mgpt-6.2, gpt6.2,
#      gpt_6.2, gpt-6-2, JSON model fields, and BB seat model=... fields).
#   2. Full resolved Clavain routing policy (primary + ENTIRE fallback_chain
#      via `ic --json route dispatch` with direct routing.yaml fallback when
#      `ic` is unavailable), failing closed (exit 3) if ANY model in primary or
#      fallback_chain matches excluded gpt-6.2* or if the policy/chain is
#      missing, unreadable, or empty.
verify_plan_and_policy() {
  local out_file="$1"
  local err_file="$2"
  local eff_policy="${POLICY_FILE:-${CLAVAIN_ROUTING_POLICY:-$CLAVAIN_ROOT/config/routing.yaml}}"
  local eff_context="${CONTEXT_FILE:-${CLAVAIN_DECISION_CONTEXT:-}}"
  local eff_profile="${CLAVAIN_POLICY_PROFILE:-}"
  local rc=0

  python3 - \
    "$out_file" "$err_file" "$ROLE" "$PRODUCER_IDENTITY" \
    "$eff_policy" "$eff_context" "$eff_profile" <<'PY' || rc=$?
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

out_path, err_path, role, producer_identity, policy_path, context_path, policy_profile = sys.argv[1:8]

EXCLUDED_MODEL_RE = re.compile(
    r"(?:^|[^a-z0-9])gpt(?:[-_]?6[._-]2)(?:$|[^0-9])",
    re.IGNORECASE,
)
JSON_MODEL_KEYS = {"model", "model_identity", "primary_model", "reviewer_model"}
JSON_SKIP_KEYS = {
    "producer_identity", "producer_model", "prompt", "message",
    "text", "rationale", "description", "excluded",
}


def fail_policy(msg: str) -> None:
    sys.stderr.write(f"Error: {msg}\n")
    sys.exit(3)


def is_excluded_model(val: str) -> bool:
    return bool(val and EXCLUDED_MODEL_RE.search(val))


def split_shell_tokens(line: str) -> list[str]:
    """Split a dry-run command line into argv tokens (handles '...', "...", $'...', \\)."""
    tokens: list[str] = []
    n = len(line)
    i = 0
    while i < n:
        while i < n and line[i] in (" ", "\t", "\r"):
            i += 1
        if i >= n:
            break
        if line.startswith(("&&", "||", "|&"), i):
            tokens.append(line[i : i + 2])
            i += 2
            continue
        if line[i] in (";", "|"):
            tokens.append(line[i])
            i += 1
            continue
        buf: list[str] = []
        while i < n:
            ch = line[i]
            if ch in (" ", "\t", "\r", ";", "|") or line.startswith(("&&", "||"), i):
                break
            if ch == "\\" and i + 1 < n:
                buf.append(line[i + 1])
                i += 2
                continue
            if ch == "'":
                i += 1
                end = line.find("'", i)
                if end == -1:
                    buf.append(line[i:])
                    i = n
                else:
                    buf.append(line[i:end])
                    i = end + 1
                continue
            if ch == "$" and i + 1 < n and line[i + 1] == "'":
                i += 2
                while i < n and line[i] != "'":
                    if line[i] == "\\" and i + 1 < n:
                        buf.append(line[i + 1])
                        i += 2
                    else:
                        buf.append(line[i])
                        i += 1
                if i < n and line[i] == "'":
                    i += 1
                continue
            if ch == '"':
                i += 1
                while i < n and line[i] != '"':
                    if line[i] == "\\" and i + 1 < n and line[i + 1] in ('"', "\\", "$", "`"):
                        buf.append(line[i + 1])
                        i += 2
                    else:
                        buf.append(line[i])
                        i += 1
                if i < n and line[i] == '"':
                    i += 1
                continue
            buf.append(ch)
            i += 1
        tokens.append("".join(buf))
    return tokens


def extract_models_from_json(obj: object, out: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in JSON_SKIP_KEYS:
                continue
            if k in JSON_MODEL_KEYS and isinstance(v, str) and v.strip():
                out.append(v.strip())
            else:
                extract_models_from_json(v, out)
    elif isinstance(obj, list):
        for item in obj:
            extract_models_from_json(item, out)


def extract_models_from_dry_run(out_text: str, err_text: str) -> list[str]:
    if not (out_text + err_text).strip():
        fail_policy("refusing dispatch: dry-run produced an empty execution plan")

    # Strip the echoed `# Prompt (N bytes):` trailer block so prompt prose is never parsed.
    plan_lines: list[str] = []
    for line in out_text.splitlines():
        if re.match(r"^\s*#\s*Prompt\b", line):
            break
        plan_lines.append(line)

    models: list[str] = []

    # 1. Whole-output JSON check (if dry-run emitted a JSON object directly).
    stripped_plan = "\n".join(plan_lines).strip()
    if stripped_plan.startswith("{"):
        try:
            parsed = json.loads(stripped_plan)
            if isinstance(parsed, dict):
                extract_models_from_json(parsed, models)
        except Exception:
            pass

    # 2. Line-by-line structured extraction (plan stdout + stderr headers).
    for line in plan_lines + err_text.splitlines():
        s = line.strip()
        if not s:
            continue

        # JSON object on a single line.
        if s.startswith("{") and s.endswith("}"):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, dict):
                    extract_models_from_json(parsed, models)
                    continue
            except Exception:
                pass

        # `# Tier: <tier> → model: <model>` header emitted by dispatch.sh.
        tier_m = re.match(r"^#\s*Tier:.*\bmodel:\s*(\S+)", s)
        if tier_m:
            val = tier_m.group(1).strip()
            if val and val != "<default>":
                models.append(val)
            continue

        # Ignore other comment lines (`# Would execute:`, `# Env:`, `# Template:`).
        if s.startswith("#"):
            continue

        # `BB execution seat: role=... backend=... model=<val> ...`
        if s.lower().startswith("bb execution seat:"):
            for tok in split_shell_tokens(s):
                if tok.startswith(("model=", "model_identity=")):
                    val = tok.split("=", 1)[1].strip()
                    if val:
                        models.append(val)
            continue

        # Shell command line: extract ONLY explicit model flags/fields from argv.
        tokens = split_shell_tokens(s)
        idx = 0
        total = len(tokens)
        while idx < total:
            tok = tokens[idx]
            if tok in ("&&", "||", "|&", ";", "|"):
                idx += 1
                continue
            if tok in ("--producer-identity", "--prompt", "--prompt-file"):
                idx += 2
                continue
            if tok.startswith(("--producer-identity=", "--prompt=", "--prompt-file=")):
                idx += 1
                continue
            if tok in ("-m", "--model", "--model-identity"):
                if idx + 1 < total and tokens[idx + 1]:
                    models.append(tokens[idx + 1])
                    idx += 2
                    continue
            if tok.startswith("-m") and len(tok) > 2:
                val = tok[2:].lstrip("=")
                if val and not any(c.isspace() for c in val):
                    models.append(val)
                idx += 1
                continue
            if tok.startswith(("--model=", "--model-identity=")):
                val = tok.split("=", 1)[1]
                if val and not any(c.isspace() for c in val):
                    models.append(val)
                idx += 1
                continue
            if tok == "-c" and idx + 1 < total:
                cfg_arg = tokens[idx + 1]
                if cfg_arg.startswith(("model=", "model_identity=")):
                    val = cfg_arg.split("=", 1)[1].strip().strip("\"'")
                    if val and not any(c.isspace() for c in val):
                        models.append(val)
                idx += 2
                continue
            if tok.startswith("-cmodel="):
                val = tok[len("-cmodel=") :].strip().strip("\"'")
                if val and not any(c.isspace() for c in val):
                    models.append(val)
                idx += 1
                continue
            idx += 1

    return models


def _load_yaml_fallback(text: str) -> dict:
    """Minimal indentation-based YAML reader for dispatch.{roles,tiers,model_aliases}
    and reasoning.profiles when PyYAML is absent."""
    # Try PyYAML first when installed.
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(text)
        if isinstance(data, dict):
            return data
        return {}
    except ImportError:
        pass
    except Exception as exc:
        fail_policy(f"refusing dispatch: failed to parse Clavain routing policy YAML: {exc}")

    # Pure-stdlib subset parser sufficient for Clavain routing.yaml dispatch/reasoning sections.
    root: dict = {}
    stack: list[tuple[int, dict, str | None]] = [(-1, root, None)]
    skip_block_indent: int | None = None

    def parse_scalar(raw: str):
        val = raw.strip()
        if not val:
            return None
        if val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            if not inner:
                return []
            return [parse_scalar(part) for part in inner.split(",")]
        if val == "{}":
            return {}
        if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
            return val[1:-1]
        return val

    for raw_line in text.splitlines():
        raw_stripped = raw_line.strip()
        if skip_block_indent is not None:
            if not raw_stripped:
                continue
            cur_indent = len(raw_line) - len(raw_line.lstrip(" "))
            if cur_indent > skip_block_indent:
                continue
            skip_block_indent = None

        # Strip inline comments outside quotes.
        cleaned = []
        in_sq = False
        in_dq = False
        for ch in raw_line:
            if ch == "'" and not in_dq:
                in_sq = not in_sq
            elif ch == '"' and not in_sq:
                in_dq = not in_dq
            elif ch == "#" and not in_sq and not in_dq:
                break
            cleaned.append(ch)
        line = "".join(cleaned).rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        stripped = line.lstrip(" ")
        if stripped.startswith("- "):
            while len(stack) > 1 and stack[-1][0] > indent:
                stack.pop()
            if len(stack) >= 2:
                _cur_ind, cur_container, cur_key = stack[-1]
                parent_container = stack[-2][1]
                if cur_key is not None and isinstance(parent_container, dict):
                    if isinstance(parent_container.get(cur_key), dict) and not parent_container[cur_key]:
                        parent_container[cur_key] = []
                    if isinstance(parent_container.get(cur_key), list):
                        parent_container[cur_key].append(parse_scalar(stripped[2:]))
            continue
        if ":" not in stripped:
            continue
        key, rest = stripped.split(":", 1)
        key = key.strip().strip("\"'")
        rest = rest.strip()
        while len(stack) > 1 and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1]
        if rest in (">-", "|", ">", "|-", ">+", "|+"):
            parent[key] = ""
            skip_block_indent = indent
        elif rest == "":
            child: dict = {}
            parent[key] = child
            stack.append((indent, child, key))
        else:
            parent[key] = parse_scalar(rest)
    return root


def resolve_policy_candidates_via_ic() -> list[tuple[str, str, str, str]] | None:
    ic_bin = shutil.which("ic")
    if not ic_bin:
        return None
    cmd = [
        ic_bin,
        "--json",
        "route",
        "dispatch",
        f"--role={role}",
        f"--policy={policy_path}",
        f"--producer-identity={producer_identity}",
    ]
    if context_path:
        cmd.append(f"--context-file={context_path}")
    if policy_profile:
        cmd.append(f"--policy-profile={policy_profile}")

    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        err_msg = (res.stderr or res.stdout).strip()
        fail_policy(
            f"refusing dispatch: could not resolve Clavain routing policy / fallback_chain "
            f"via ic for role '{role}': {err_msg or f'exit {res.returncode}'}"
        )
    try:
        data = json.loads(res.stdout)
    except Exception as exc:
        fail_policy(f"refusing dispatch: invalid JSON from ic route dispatch: {exc}")

    if not isinstance(data, dict) or not isinstance(data.get("profile"), dict):
        fail_policy(f"refusing dispatch: ic route dispatch returned empty profile for role '{role}'")

    candidates: list[tuple[str, str, str, str]] = []
    p_ref = str(data.get("profile_ref") or "")
    p_obj = data["profile"]
    candidates.append(
        ("primary", p_ref, str(p_obj.get("model") or ""), str(p_obj.get("model_identity") or ""))
    )

    chain = data.get("fallback_chain")
    if chain is not None and not isinstance(chain, list):
        fail_policy("refusing dispatch: malformed fallback_chain in ic route dispatch output")
    for idx, entry in enumerate(chain or []):
        if not isinstance(entry, dict) or not isinstance(entry.get("profile"), dict):
            fail_policy(f"refusing dispatch: malformed fallback_chain[{idx}] entry")
        f_ref = str(entry.get("profile_ref") or "")
        f_obj = entry["profile"]
        candidates.append(
            (
                f"fallback_chain[{idx}]",
                f_ref,
                str(f_obj.get("model") or ""),
                str(f_obj.get("model_identity") or ""),
            )
        )
    return candidates


def resolve_policy_candidates_via_yaml() -> list[tuple[str, str, str, str]]:
    try:
        text = Path(policy_path).read_text(encoding="utf-8")
    except OSError as exc:
        fail_policy(f"refusing dispatch: cannot read Clavain routing policy '{policy_path}': {exc}")

    data = _load_yaml_fallback(text)
    dispatch = data.get("dispatch")
    if not isinstance(dispatch, dict):
        fail_policy(f"refusing dispatch: routing policy '{policy_path}' has no dispatch section")

    roles = dispatch.get("roles")
    tiers = dispatch.get("tiers")
    aliases = dispatch.get("model_aliases") or {}
    if not isinstance(roles, dict) or not isinstance(tiers, dict):
        fail_policy(f"refusing dispatch: routing policy '{policy_path}' lacks dispatch.roles or dispatch.tiers")

    head_tier = None
    if policy_profile:
        reasoning = data.get("reasoning")
        if isinstance(reasoning, dict):
            profiles = reasoning.get("profiles")
            if isinstance(profiles, dict) and isinstance(profiles.get(policy_profile), dict):
                prof_roles = profiles[policy_profile].get("roles")
                if isinstance(prof_roles, dict) and role in prof_roles:
                    head_tier = prof_roles[role]
    if not head_tier:
        head_tier = roles.get(role)
    if not isinstance(head_tier, str) or not head_tier:
        fail_policy(f"refusing dispatch: role '{role}' not defined in routing policy '{policy_path}'")

    canonical_producer = aliases.get(producer_identity, producer_identity) if isinstance(aliases, dict) else producer_identity

    candidates: list[tuple[str, str, str, str]] = []
    queue: list[str] = [head_tier]
    visited: set[str] = set()
    while queue:
        tier_name = queue.pop(0)
        if tier_name in visited:
            continue
        visited.add(tier_name)
        tier_obj = tiers.get(tier_name)
        if not isinstance(tier_obj, dict):
            continue
        raw_model = str(tier_obj.get("model") or "")
        resolved_model = str(aliases.get(raw_model, raw_model)) if isinstance(aliases, dict) else raw_model
        if resolved_model and resolved_model != canonical_producer and raw_model != producer_identity:
            pos = "primary" if not candidates else f"fallback_chain[{len(candidates) - 1}]"
            candidates.append((pos, tier_name, raw_model, resolved_model))
        fbs = tier_obj.get("fallbacks") or []
        if isinstance(fbs, list):
            for fb in fbs:
                if isinstance(fb, str) and fb not in visited:
                    queue.append(fb)
    return candidates


# 1. Inspect dry-run plan output (fail closed on empty plan or excluded model flags/fields).
out_text = Path(out_path).read_text(encoding="utf-8", errors="replace")
err_text = Path(err_path).read_text(encoding="utf-8", errors="replace")
dry_run_models = extract_models_from_dry_run(out_text, err_text)
if not dry_run_models:
    fail_policy("refusing dispatch: dry-run plan did not resolve an identifiable reviewer model")

for m in dry_run_models:
    if is_excluded_model(m):
        fail_policy(
            f"refusing dispatch: resolved reviewer plan selects excluded model '{m}' "
            f"(gpt-6.2* is excluded; use gpt-6.3* or another eligible cross-lab model)"
        )

# 2. Inspect full Clavain routing policy (primary + ENTIRE fallback_chain).
policy_file_obj = Path(policy_path)
if not policy_file_obj.is_file() or not os.access(policy_file_obj, os.R_OK) or policy_file_obj.stat().st_size == 0:
    fail_policy(
        f"refusing dispatch: Clavain routing policy is missing, unreadable, or empty: {policy_path}"
    )

policy_candidates = resolve_policy_candidates_via_ic()
if policy_candidates is None:
    policy_candidates = resolve_policy_candidates_via_yaml()

if not policy_candidates:
    fail_policy(
        f"refusing dispatch: Clavain routing policy resolved zero candidate profiles for role '{role}'"
    )

for position, prof_ref, raw_model, model_ident in policy_candidates:
    if not raw_model and not model_ident:
        fail_policy(
            f"refusing dispatch: Clavain routing policy {position} profile '{prof_ref}' has no model"
        )
    for field_val in (raw_model, model_ident):
        if is_excluded_model(field_val):
            fail_policy(
                f"refusing dispatch: Clavain routing policy for role '{role}' "
                f"(producer '{producer_identity}') includes excluded model '{field_val}' "
                f"in {position} profile '{prof_ref}' (gpt-6.2* is excluded even as fallback; "
                f"update routing.yaml to gpt-6.3* or another eligible cross-lab model)"
            )
PY
  if [[ "$rc" -ne 0 ]]; then
    exit "$rc"
  fi
}

preflight_out="$(mktemp)"
preflight_err="$(mktemp)"
cleanup_preflight() {
  rm -f -- "${preflight_out:-}" "${preflight_err:-}"
}
trap cleanup_preflight EXIT

preflight_rc=0
bash "$DISPATCH_SH" --role "$ROLE" --dry-run "${REVIEW_ARGS[@]}" >"$preflight_out" 2>"$preflight_err" || preflight_rc=$?
if [[ "$preflight_rc" -ne 0 ]]; then
  [[ ! -s "$preflight_out" ]] || cat "$preflight_out"
  [[ ! -s "$preflight_err" ]] || cat "$preflight_err" >&2
  exit "$preflight_rc"
fi

verify_plan_and_policy "$preflight_out" "$preflight_err"

# Default mode: zero-spend dry-run verification only.
if [[ "$MODE_EXECUTE" != true ]]; then
  [[ ! -s "$preflight_out" ]] || cat "$preflight_out"
  [[ ! -s "$preflight_err" ]] || cat "$preflight_err" >&2
  exit 0
fi

# Opt-in live execution (only after dry-run preflight + full-chain policy check passed).
cleanup_preflight
trap - EXIT

if [[ -n "$ENROLLMENT_ID" ]]; then
  exec python3 "$TASK_DELIVERY_PY" \
    --db "$TASK_DB" \
    dispatch \
    --enrollment-id "$ENROLLMENT_ID" \
    --role "$ROLE" \
    -- "${REVIEW_ARGS[@]}"
fi

exec bash "$DISPATCH_SH" --role "$ROLE" "${REVIEW_ARGS[@]}"
