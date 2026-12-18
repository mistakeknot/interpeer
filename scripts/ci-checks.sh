#!/usr/bin/env bash
# Independent CI baseline checks for mistakeknot/interpeer (mk-f313.8 / mk-ag2s.106).
# Reproducible, offline, zero network calls, zero paid inference.
set -euo pipefail

if [[ "${CI:-}" == "true" ]]; then
  [[ -n "${CI_SOURCE_SHA:-}" ]] || { echo "CI_SOURCE_SHA required when CI=true" >&2; exit 2; }
  [[ -e .git && "$(git rev-parse HEAD)" == "$CI_SOURCE_SHA" ]] || {
    echo "source checkout does not match admitted CI_SOURCE_SHA" >&2
    exit 2
  }
fi

if [[ "${INTERPEER_CI_RUNNING:-0}" == "1" ]]; then
  echo "recursive ci-checks.sh invocation blocked" >&2
  exit 2
fi
export INTERPEER_CI_RUNNING=1

python3 --version
python3 -c 'import yaml; print("PyYAML " + yaml.__version__)'
python3 -m pytest --version

echo "== shell syntax =="
for sh_file in scripts/*.sh; do
  [[ -f "$sh_file" ]] || continue
  bash -n "$sh_file"
done

echo "== manifest JSON validation =="
python3 - <<'PY'
import json
from pathlib import Path

for rel in (".claude-plugin/plugin.json", "kimi.plugin.json"):
    path = Path(rel)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{rel} must be a JSON object"
    assert data.get("name") == "interpeer", f"{rel} unexpected name: {data.get('name')!r}"
print("manifests OK")
PY

echo "== pytest structural =="
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
out="$work/pytest.out"

export PYTHONDONTWRITEBYTECODE=1
cd tests
set +e
env -u PYTEST_ADDOPTS -u FORCE_COLOR -u PY_COLORS \
  python3 -m pytest --color=no -q -ra -p no:cacheprovider structural 2>&1 | tee "$out"
rc=("${PIPESTATUS[@]}")
set -e
[[ ${rc[0]} -eq 0 ]] || { echo "pytest failed (exit ${rc[0]})" >&2; exit "${rc[0]}"; }
[[ ${rc[1]} -eq 0 ]] || { echo "could not record pytest report" >&2; exit 2; }

if grep -qE '^SKIPPED|(^|, )[0-9]+ skipped( |,|$)' "$out"; then
  echo "unexpected skipped tests in interpeer structural suite" >&2
  exit 2
fi
if grep -qE '(^|, )[0-9]+ deselected( |,|$)' "$out"; then
  echo "unexpected deselected tests in interpeer structural suite" >&2
  exit 2
fi
