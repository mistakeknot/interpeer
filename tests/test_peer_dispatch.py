#!/usr/bin/env python3
"""Isolated tests for interpeer canonical dispatch.sh routing (mk-f313.8)."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
PEER_DISPATCH = ROOT_DIR / "scripts" / "peer-dispatch.sh"

CLEAN_ROUTING_YAML = """\
reasoning:
  frontier_models: [gpt-6.3-astra, claude-opus-5-5]
dispatch:
  model_aliases:
    opus: claude-opus-5-5
    sonnet: claude-sonnet-5-5
  roles:
    validation: validation-opus
    cross-lab-review: crosslab-astra
    plan-review: review-opus
  cross_lab_first: [validation, cross-lab-review, plan-review]
  tiers:
    validation-opus:
      role: validation
      backend: claude
      model: claude-opus-5-5
      reasoning_effort: medium
      service_tier: standard
      fallbacks: [validation-sonnet, validation-astra]
    validation-sonnet:
      role: validation
      backend: claude
      model: claude-sonnet-5-5
      reasoning_effort: medium
      service_tier: standard
      fallbacks: [validation-astra]
    validation-astra:
      role: validation
      backend: codex
      model: gpt-6.3-astra
      reasoning_effort: medium
      service_tier: standard
      fallbacks: [validation-opus, validation-sonnet]
    crosslab-astra:
      role: cross-lab-review
      backend: codex
      model: gpt-6.3-astra
      reasoning_effort: medium
      service_tier: standard
      fallbacks: [crosslab-opus]
    crosslab-opus:
      role: cross-lab-review
      backend: claude
      model: claude-opus-5-5
      reasoning_effort: medium
      service_tier: standard
    review-opus:
      role: plan-review
      backend: claude
      model: claude-opus-5-5
      reasoning_effort: medium
      service_tier: standard
      fallbacks: [review-astra]
    review-astra:
      role: plan-review
      backend: codex
      model: gpt-6.3-astra
      reasoning_effort: medium
      service_tier: standard
"""

# Mirrors real public mistakeknot/Clavain commit 63d84c9a config/routing.yaml
# where validation (validation-opus -> validation-sonnet -> validation-sol) and
# plan-review (review-opus -> review-astra) carry gpt-6.2* in fallback_chain.
CLAVAIN_63D84C9A_ROUTING_YAML = """\
reasoning:
  frontier_models: [gpt-6.2-astra, claude-opus-5-5, claude-fable-5-2]
dispatch:
  model_aliases:
    opus: claude-opus-5-5
    sonnet: claude-sonnet-5-5
    k3: kimi-code/k3
  roles:
    validation: validation-opus
    cross-lab-review: crosslab-sol
    plan-review: review-opus
  cross_lab_first: [validation, cross-lab-review, plan-review]
  tiers:
    validation-opus:
      role: validation
      backend: claude
      model: claude-opus-5-5
      reasoning_effort: medium
      service_tier: standard
      fallbacks: [validation-sonnet, validation-sol, validation-kimi]
    validation-sonnet:
      role: validation
      backend: claude
      model: claude-sonnet-5-5
      reasoning_effort: medium
      service_tier: standard
      fallbacks: [validation-sol, validation-kimi]
    validation-sol:
      role: validation
      backend: codex
      model: gpt-6.2-sol
      reasoning_effort: medium
      service_tier: standard
      fallbacks: [validation-opus, validation-sonnet]
    validation-kimi:
      role: validation
      backend: kimi
      model: kimi-code/k3
      reasoning_effort: high
      service_tier: standard
      fallbacks: [validation-sol]
    review-opus:
      role: plan-review
      backend: claude
      model: claude-opus-5-5
      reasoning_effort: medium
      service_tier: standard
      fallbacks: [review-astra]
    review-astra:
      role: plan-review
      backend: codex
      model: gpt-6.2-astra
      reasoning_effort: medium
      service_tier: standard
    crosslab-sol:
      role: cross-lab-review
      backend: codex
      model: gpt-6.2-sol
      reasoning_effort: medium
      service_tier: standard
      fallbacks: [crosslab-astra, crosslab-opus]
    crosslab-astra:
      role: cross-lab-review
      backend: codex
      model: gpt-6.2-astra
      reasoning_effort: xhigh
      service_tier: standard
    crosslab-opus:
      role: cross-lab-review
      backend: claude
      model: claude-opus-5-5
      reasoning_effort: medium
      service_tier: standard
      fallbacks: [validation-kimi]
"""


def _make_executable(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _create_mock_clavain(
    base: Path,
    *,
    dry_run_stdout: str = "codex exec -s read-only -m gpt-6.3-astra 'review prompt'\n",
    dry_run_stderr: str = "# Would execute:\n",
    dry_run_exit: int = 0,
    live_stdout: str = "LIVE_DISPATCH_OK\n",
    live_exit: int = 0,
    with_task_delivery: bool = True,
    task_delivery_exit: int = 0,
    task_delivery_roles: set[str] | None = None,
    routing_yaml: str | None = CLEAN_ROUTING_YAML,
) -> dict[str, Path]:
    clavain_root = base / "clavain"
    (clavain_root / "skills").mkdir(parents=True, exist_ok=True)
    log_file = base / "dispatch-calls.jsonl"
    td_log = base / "task-delivery-calls.jsonl"

    if routing_yaml is not None:
        (clavain_root / "config").mkdir(parents=True, exist_ok=True)
        (clavain_root / "config" / "routing.yaml").write_text(routing_yaml, encoding="utf-8")

    dry_out_file = base / "mock-dry-out.txt"
    dry_err_file = base / "mock-dry-err.txt"
    live_out_file = base / "mock-live-out.txt"
    dry_out_file.parent.mkdir(parents=True, exist_ok=True)
    dry_out_file.write_text(dry_run_stdout, encoding="utf-8")
    dry_err_file.write_text(dry_run_stderr, encoding="utf-8")
    live_out_file.write_text(live_stdout, encoding="utf-8")

    dispatch_script = f"""#!/usr/bin/env bash
set -euo pipefail
python3 - {json.dumps(str(log_file))} "$@" <<'PY'
import json, sys
log_path = sys.argv[1]
args = sys.argv[2:]
with open(log_path, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")
PY
is_dry=false
for a in "$@"; do
  if [[ "$a" == "--dry-run" ]]; then
    is_dry=true
  fi
done
if [[ "$is_dry" == true ]]; then
  cat {json.dumps(str(dry_out_file))}
  cat {json.dumps(str(dry_err_file))} >&2
  exit {dry_run_exit}
fi
cat {json.dumps(str(live_out_file))}
exit {live_exit}
"""
    _make_executable(clavain_root / "scripts" / "dispatch.sh", dispatch_script)

    if with_task_delivery:
        roles_decl = ""
        if task_delivery_roles is not None:
            roles_decl = f"ROLES = {sorted(task_delivery_roles)!r}\n"
        else:
            roles_decl = (
                'ROLES = {"main-integrator", "scout", "routine-execution", '
                '"deep-execution", "validation", "release-preparation", "cross-lab-review"}\n'
            )
        td_script = f"""#!/usr/bin/env python3
import json, sys
{roles_decl}with open({json.dumps(str(td_log))}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\\n")
print("TASK_DELIVERY_OK")
sys.exit({task_delivery_exit})
"""
        _make_executable(clavain_root / "scripts" / "task-delivery.py", td_script)

    return {
        "root": clavain_root,
        "skills": clavain_root / "skills",
        "log": log_file,
        "td_log": td_log,
    }


def _read_calls(log_file: Path) -> list[list[str]]:
    if not log_file.exists():
        return []
    return [
        json.loads(line)
        for line in log_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _run_wrapper(
    args: list[str],
    *,
    home: Path,
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
    }
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        ["bash", str(PEER_DISPATCH), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def _setup_workspace(tmp_path: Path) -> dict[str, Path]:
    home = tmp_path / "home"
    project = tmp_path / "project"
    out_dir = tmp_path / "out"
    home.mkdir()
    project.mkdir()
    out_dir.mkdir()
    prompt = tmp_path / "prompt.md"
    prompt.write_text("Review src/auth.ts for correctness and security.\n", encoding="utf-8")
    output = out_dir / "response.md"
    return {
        "home": home,
        "project": project,
        "prompt": prompt,
        "output": output,
    }


def test_plugin_metadata_and_scripts_integrity() -> None:
    assert PEER_DISPATCH.is_file()
    assert os.access(PEER_DISPATCH, os.X_OK)

    syntax = subprocess.run(["bash", "-n", str(PEER_DISPATCH)], capture_output=True, text=True)
    assert syntax.returncode == 0, syntax.stderr

    claude = json.loads((ROOT_DIR / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    kimi = json.loads((ROOT_DIR / "kimi.plugin.json").read_text(encoding="utf-8"))
    assert claude["name"] == "interpeer"
    assert kimi["name"] == "interpeer"
    assert claude["version"] == kimi["version"]

    sh_scripts = sorted(p.name for p in (ROOT_DIR / "scripts").glob("*.sh"))
    assert sh_scripts == ["bump-version.sh", "ci-checks.sh", "peer-dispatch.sh", "validate-gitleaks-waivers.sh"]

    waivers = subprocess.run(
        ["bash", str(ROOT_DIR / "scripts" / "validate-gitleaks-waivers.sh")],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
    )
    assert waivers.returncode == 0, waivers.stderr


def test_help_exits_zero_without_invoking_dispatch(tmp_path: Path) -> None:
    ws = _setup_workspace(tmp_path)
    res = _run_wrapper(["--help"], home=ws["home"])
    assert res.returncode == 0
    assert "peer-dispatch.sh" in res.stdout
    assert "--producer-identity" in res.stdout
    assert "--dry-run" in res.stdout


def test_default_mode_is_zero_spend_dry_run_with_exact_args(tmp_path: Path) -> None:
    ws = _setup_workspace(tmp_path)
    mock = _create_mock_clavain(tmp_path)

    res = _run_wrapper(
        [
            "--clavain-root",
            str(mock["root"]),
            "--producer-identity",
            "claude-opus-5-5",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
            "-o",
            str(ws["output"]),
        ],
        home=ws["home"],
    )
    assert res.returncode == 0, res.stderr
    assert "gpt-6.3-astra" in res.stdout
    assert "LIVE_DISPATCH_OK" not in res.stdout

    calls = _read_calls(mock["log"])
    assert calls == [
        [
            "--role",
            "validation",
            "--dry-run",
            "--producer-identity",
            "claude-opus-5-5",
            "--validator-relationship",
            "independent",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
            "-o",
            str(ws["output"]),
        ]
    ]


def test_optional_governed_flags_and_env_precedence(tmp_path: Path) -> None:
    ws = _setup_workspace(tmp_path)
    mock = _create_mock_clavain(tmp_path)
    policy = tmp_path / "routing.yaml"
    policy.write_text(CLEAN_ROUTING_YAML, encoding="utf-8")
    ctx = tmp_path / "ctx.json"
    ctx.write_text('{"reasons":[],"rationale":"low-risk peer review"}\n', encoding="utf-8")
    packet = tmp_path / "packet.md"
    packet.write_text("# Verified Review Packet\n", encoding="utf-8")
    sha = "a" * 40

    # CLI --producer-identity overrides env vars
    res = _run_wrapper(
        [
            "--role=cross-lab-review",
            "--producer-identity=gpt-6.3-astra",
            "--validator-relationship=different-model",
            f"--cd={ws['project']}",
            f"--review-packet={packet}",
            f"--output={ws['output']}",
            "--bead=mk-f313.8",
            f"--policy={policy}",
            f"--context-file={ctx}",
            f"--round-head={sha}",
            "--name=peer-check",
        ],
        home=ws["home"],
        env_extra={
            "INTERPEER_CLAVAIN_ROOT": str(mock["root"]),
            "INTERPEER_PRODUCER_IDENTITY": "env-should-not-win",
            "PRODUCER_IDENTITY": "legacy-should-not-win",
        },
    )
    assert res.returncode == 0, res.stderr
    calls = _read_calls(mock["log"])
    assert calls == [
        [
            "--role",
            "cross-lab-review",
            "--dry-run",
            "--producer-identity",
            "gpt-6.3-astra",
            "--validator-relationship",
            "different-model",
            "-C",
            str(ws["project"]),
            "--review-packet",
            str(packet),
            "-o",
            str(ws["output"]),
            "--bead",
            "mk-f313.8",
            "--policy",
            str(policy),
            "--context-file",
            str(ctx),
            "--round-head",
            sha,
            "--name",
            "peer-check",
        ]
    ]


def test_producer_identity_env_fallback_chain(tmp_path: Path) -> None:
    ws = _setup_workspace(tmp_path)
    mock = _create_mock_clavain(tmp_path)
    base_args = [
        "--clavain-root",
        str(mock["root"]),
        "-C",
        str(ws["project"]),
        "--prompt-file",
        str(ws["prompt"]),
    ]

    r1 = _run_wrapper(
        base_args,
        home=ws["home"],
        env_extra={"PRODUCER_IDENTITY": "claude-sonnet-4-6"},
    )
    assert r1.returncode == 0, r1.stderr

    r2 = _run_wrapper(
        base_args,
        home=ws["home"],
        env_extra={
            "INTERPEER_PRODUCER_IDENTITY": "claude-opus-5-5",
            "PRODUCER_IDENTITY": "claude-sonnet-4-6",
        },
    )
    assert r2.returncode == 0, r2.stderr

    calls = _read_calls(mock["log"])
    assert calls[0][calls[0].index("--producer-identity") + 1] == "claude-sonnet-4-6"
    assert calls[1][calls[1].index("--producer-identity") + 1] == "claude-opus-5-5"


@pytest.mark.parametrize("target_kind", ["skills_subdir", "repo_root"])
def test_canonical_clavain_symlink_resolution(tmp_path: Path, target_kind: str) -> None:
    ws = _setup_workspace(tmp_path)
    mock = _create_mock_clavain(tmp_path)
    link_dir = ws["home"] / ".agents" / "skills"
    link_dir.mkdir(parents=True)
    target = mock["skills"] if target_kind == "skills_subdir" else mock["root"]
    (link_dir / "clavain").symlink_to(target)

    res = _run_wrapper(
        [
            "--producer-identity",
            "claude-opus-5-5",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
        ],
        home=ws["home"],
    )
    assert res.returncode == 0, res.stderr
    assert len(_read_calls(mock["log"])) == 1


def test_never_falls_back_to_cached_plugin_dispatcher(tmp_path: Path) -> None:
    ws = _setup_workspace(tmp_path)
    # Plant a decoy cached dispatcher in ~/.claude/plugins/cache without ~/.agents/skills/clavain.
    decoy = ws["home"] / ".claude" / "plugins" / "cache" / "clavain" / "1.0.0" / "scripts" / "dispatch.sh"
    _make_executable(decoy, "#!/usr/bin/env bash\necho DECOY_SHOULD_NOT_RUN\nexit 0\n")

    res = _run_wrapper(
        [
            "--producer-identity",
            "claude-opus-5-5",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
        ],
        home=ws["home"],
    )
    assert res.returncode == 1
    assert "DECOY_SHOULD_NOT_RUN" not in res.stdout
    assert "canonical Clavain skill link not found" in res.stderr


def test_fails_closed_when_clavain_link_broken_or_dispatch_missing_or_empty(tmp_path: Path) -> None:
    ws = _setup_workspace(tmp_path)
    link_dir = ws["home"] / ".agents" / "skills"
    link_dir.mkdir(parents=True)
    (link_dir / "clavain").symlink_to(tmp_path / "does-not-exist")

    base = [
        "--producer-identity",
        "claude-opus-5-5",
        "-C",
        str(ws["project"]),
        "--prompt-file",
        str(ws["prompt"]),
    ]

    r_broken = _run_wrapper(base, home=ws["home"])
    assert r_broken.returncode == 1

    # Missing scripts/dispatch.sh
    empty_clavain = tmp_path / "empty-clavain"
    (empty_clavain / "scripts").mkdir(parents=True)
    r_missing = _run_wrapper(["--clavain-root", str(empty_clavain), *base], home=ws["home"])
    assert r_missing.returncode == 1
    assert "missing, unreadable, or empty" in r_missing.stderr

    # Empty 0-byte scripts/dispatch.sh
    (empty_clavain / "scripts" / "dispatch.sh").write_text("", encoding="utf-8")
    r_empty = _run_wrapper(["--clavain-root", str(empty_clavain), *base], home=ws["home"])
    assert r_empty.returncode == 1
    assert "missing, unreadable, or empty" in r_empty.stderr


@pytest.mark.parametrize(
    "bad_args,env_extra,expected_err",
    [
        # Missing producer identity even when CLAUDECODE=1 / CODEX_SANDBOX=seatbelt are set
        ([], {"CLAUDECODE": "1", "CODEX_SANDBOX": "seatbelt"}, "missing --producer-identity"),
        (["--producer-identity", "   "], {}, "invalid --producer-identity"),
        (["--producer-identity", "-C"], {}, "invalid --producer-identity"),
        (["--producer-identity", "bad id with spaces"], {}, "invalid --producer-identity"),
        (["--producer-identity", "claude-opus-5-5", "--role", "routine-execution"], {}, "unsupported --role"),
        (["--producer-identity", "claude-opus-5-5", "--role", "VALIDATION"], {}, "unsupported --role"),
        (["--producer-identity", "claude-opus-5-5", "--model", "gpt-6.2-sol"], {}, "refused"),
        (["--producer-identity", "claude-opus-5-5", "-m", "gpt-6.3-astra"], {}, "refused"),
        (["--producer-identity", "claude-opus-5-5", "--to", "codex"], {}, "refused"),
        (["--producer-identity", "claude-opus-5-5", "--tier", "fast"], {}, "refused"),
        (["--producer-identity", "claude-opus-5-5", "--claude-unsafe"], {}, "refused"),
        (["--producer-identity", "claude-opus-5-5", "--kimi-unsafe"], {}, "refused"),
        (["--producer-identity", "claude-opus-5-5", "--unknown-flag"], {}, "unknown or unsupported"),
        (["--producer-identity", "claude-opus-5-5", "--dry-run", "--execute"], {}, "mutually exclusive"),
        (["--producer-identity", "claude-opus-5-5", "--enrollment-id", "enr-1"], {}, "must be supplied together"),
        (["--producer-identity", "claude-opus-5-5", "--clavain-root="], {}, "requires a non-empty value"),
        (["--producer-identity", "claude-opus-5-5", "--role="], {}, "requires a non-empty value"),
    ],
)
def test_strict_fail_closed_validation(
    tmp_path: Path, bad_args: list[str], env_extra: dict[str, str], expected_err: str
) -> None:
    ws = _setup_workspace(tmp_path)
    mock = _create_mock_clavain(tmp_path)

    res = _run_wrapper(
        [
            "--clavain-root",
            str(mock["root"]),
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
            *bad_args,
        ],
        home=ws["home"],
        env_extra=env_extra,
    )
    assert res.returncode == 2
    assert expected_err in res.stderr
    assert _read_calls(mock["log"]) == []


@pytest.mark.parametrize(
    "dry_out",
    [
        "codex exec -s read-only -m gpt-6.2-sol 'review'\n",
        "codex exec -s read-only --model=gpt-6.2-astra 'review'\n",
        "BB execution seat: role=validation backend=codex model=gpt-6.2-sol effort=medium\n",
        '{"backend":"codex","model":"openai/gpt-6.2"}\n',
        "codex exec -m GPT-6.2-SOL 'review'\n",
    ],
)
def test_refuses_excluded_gpt_6_2_models_in_dry_run_and_execute(
    tmp_path: Path, dry_out: str
) -> None:
    ws = _setup_workspace(tmp_path)
    mock = _create_mock_clavain(tmp_path, dry_run_stdout=dry_out)

    for mode_args in ([], ["--execute"]):
        res = _run_wrapper(
            [
                "--clavain-root",
                str(mock["root"]),
                "--producer-identity",
                "claude-opus-5-5",
                "-C",
                str(ws["project"]),
                "--prompt-file",
                str(ws["prompt"]),
                *mode_args,
            ],
            home=ws["home"],
        )
        assert res.returncode == 3, f"expected policy exit 3 for {dry_out!r}, got {res.returncode}"
        assert "gpt-6.2*" in res.stderr
        assert "LIVE_DISPATCH_OK" not in res.stdout

    # Verify live execution was NEVER invoked (only the two --dry-run preflights ran)
    calls = _read_calls(mock["log"])
    assert len(calls) == 2
    assert all("--dry-run" in c for c in calls)


def test_excluded_model_guard_handles_prompt_prose_and_paths_without_false_positive(
    tmp_path: Path,
) -> None:
    # Directory path and prompt prose both mention gpt-6.2, but resolved reviewer is gpt-6.3-astra
    special_dir = tmp_path / "audit-gpt-6.2-policy"
    special_dir.mkdir()
    prompt = special_dir / "prompt.md"
    prompt_text = "Verify our policy excludes gpt-6.2 models and routes to gpt-6.3-astra."
    prompt.write_text(prompt_text, encoding="utf-8")
    ws = _setup_workspace(tmp_path)

    mock = _create_mock_clavain(
        tmp_path,
        dry_run_stdout=(
            f"cd {special_dir} && codex exec -s read-only -m gpt-6.3-astra "
            f"--prompt-file {prompt} '{prompt_text}'\n"
        ),
    )

    res = _run_wrapper(
        [
            "--clavain-root",
            str(mock["root"]),
            "--producer-identity",
            "claude-opus-5-5",
            "-C",
            str(special_dir),
            "--prompt-file",
            str(prompt),
        ],
        home=ws["home"],
    )
    assert res.returncode == 0, res.stderr

    # Conversely, if producer-identity itself is gpt-6.2-sol AND resolved model is ALSO gpt-6.2-sol,
    # the guard MUST STILL block!
    bad_mock = _create_mock_clavain(
        tmp_path / "bad",
        dry_run_stdout="codex exec -s read-only -m gpt-6.2-sol 'review'\n",
    )
    res_bad = _run_wrapper(
        [
            "--clavain-root",
            str(bad_mock["root"]),
            "--producer-identity",
            "gpt-6.2-sol",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
        ],
        home=ws["home"],
    )
    assert res_bad.returncode == 3


def test_execute_runs_preflight_then_live_dispatch(tmp_path: Path) -> None:
    ws = _setup_workspace(tmp_path)
    mock = _create_mock_clavain(tmp_path)

    res = _run_wrapper(
        [
            "--execute",
            "--clavain-root",
            str(mock["root"]),
            "--producer-identity",
            "claude-opus-5-5",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
            "-o",
            str(ws["output"]),
        ],
        home=ws["home"],
    )
    assert res.returncode == 0, res.stderr
    assert "LIVE_DISPATCH_OK" in res.stdout

    calls = _read_calls(mock["log"])
    assert len(calls) == 2
    assert calls[0][:3] == ["--role", "validation", "--dry-run"]
    assert calls[1][:2] == ["--role", "validation"]
    assert "--dry-run" not in calls[1]
    assert calls[0][3:] == calls[1][2:]


def test_enrolled_dry_run_does_not_invoke_task_delivery(tmp_path: Path) -> None:
    ws = _setup_workspace(tmp_path)
    mock = _create_mock_clavain(tmp_path)
    fake_db = tmp_path / "intercore.db"
    fake_db.write_text("sqlite-fixture\n", encoding="utf-8")

    res = _run_wrapper(
        [
            "--clavain-root",
            str(mock["root"]),
            "--producer-identity",
            "claude-opus-5-5",
            "--db",
            str(fake_db),
            "--enrollment-id",
            "enr-dry-run",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
        ],
        home=ws["home"],
    )
    assert res.returncode == 0, res.stderr
    assert len(_read_calls(mock["log"])) == 1
    assert "--dry-run" in _read_calls(mock["log"])[0]
    assert _read_calls(mock["td_log"]) == []


def test_enrolled_execute_runs_preflight_then_task_delivery(tmp_path: Path) -> None:
    ws = _setup_workspace(tmp_path)
    mock = _create_mock_clavain(tmp_path)
    fake_db = tmp_path / "intercore.db"
    fake_db.write_text("sqlite-fixture\n", encoding="utf-8")

    res = _run_wrapper(
        [
            "--execute",
            "--clavain-root",
            str(mock["root"]),
            "--producer-identity",
            "claude-opus-5-5",
            "--db",
            str(fake_db),
            "--enrollment-id",
            "enr-mk-f313-8",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
            "-o",
            str(ws["output"]),
        ],
        home=ws["home"],
    )
    assert res.returncode == 0, res.stderr
    assert "TASK_DELIVERY_OK" in res.stdout

    # dispatch.sh ran ONLY for --dry-run preflight; live execution went through task-delivery.py
    dispatch_calls = _read_calls(mock["log"])
    assert len(dispatch_calls) == 1
    assert "--dry-run" in dispatch_calls[0]

    td_calls = _read_calls(mock["td_log"])
    assert td_calls == [
        [
            "--db",
            str(fake_db),
            "dispatch",
            "--enrollment-id",
            "enr-mk-f313-8",
            "--role",
            "validation",
            "--",
            "--producer-identity",
            "claude-opus-5-5",
            "--validator-relationship",
            "independent",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
            "-o",
            str(ws["output"]),
        ]
    ]


def test_enrolled_execute_fails_closed_when_task_delivery_missing(tmp_path: Path) -> None:
    ws = _setup_workspace(tmp_path)
    mock = _create_mock_clavain(tmp_path, with_task_delivery=False)
    fake_db = tmp_path / "intercore.db"
    fake_db.write_text("sqlite-fixture\n", encoding="utf-8")

    res = _run_wrapper(
        [
            "--execute",
            "--clavain-root",
            str(mock["root"]),
            "--producer-identity",
            "claude-opus-5-5",
            "--db",
            str(fake_db),
            "--enrollment-id",
            "enr-missing-td",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
        ],
        home=ws["home"],
    )
    assert res.returncode == 1
    assert "task-delivery.py" in res.stderr
    assert _read_calls(mock["log"]) == []


def test_propagates_dispatch_preflight_and_live_failures(tmp_path: Path) -> None:
    ws = _setup_workspace(tmp_path)

    # Preflight failure blocks --execute completely
    fail_pre = _create_mock_clavain(
        tmp_path / "pre",
        dry_run_stderr="Error: role 'validation' routing precheck failed\n",
        dry_run_exit=7,
    )
    r_pre = _run_wrapper(
        [
            "--execute",
            "--clavain-root",
            str(fail_pre["root"]),
            "--producer-identity",
            "claude-opus-5-5",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
        ],
        home=ws["home"],
    )
    assert r_pre.returncode == 7
    assert "routing precheck failed" in r_pre.stderr
    assert len(_read_calls(fail_pre["log"])) == 1  # live dispatch never ran

    # Live failure propagates exact exit code
    fail_live = _create_mock_clavain(tmp_path / "live", live_exit=9)
    r_live = _run_wrapper(
        [
            "--execute",
            "--clavain-root",
            str(fail_live["root"]),
            "--producer-identity",
            "claude-opus-5-5",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
        ],
        home=ws["home"],
    )
    assert r_live.returncode == 9
    assert len(_read_calls(fail_live["log"])) == 2


def test_bash_32_compatibility_and_shellcheck() -> None:
    """Verify peer-dispatch.sh is Bash 3.2+ compatible and passes shellcheck."""
    if shutil.which("shellcheck"):
        sc = subprocess.run(["shellcheck", str(PEER_DISPATCH)], capture_output=True, text=True)
        assert sc.returncode == 0, sc.stdout + sc.stderr

    src = PEER_DISPATCH.read_text(encoding="utf-8")
    for pat, desc in [
        (r"\bdeclare\s+-[a-zA-Z]*[An]", "declare -A/-n"),
        (r"\b(?:mapfile|readarray)\b", "mapfile/readarray"),
        (r"\$\{[^}]*(?:,,|\^\^|@Q)\}", "Bash 4+ parameter expansion"),
        (r"&>>|\|&", "Bash 4+ redirection"),
        (r"\bcoproc\b", "coproc"),
    ]:
        # Only check shell lines outside embedded <<'PY' ... PY blocks
        in_py = False
        for line in src.splitlines():
            if "<<'PY'" in line:
                in_py = True
                assert "$(" not in line and "<(" not in line, f"Heredoc inside substitution: {line!r}"
                continue
            if in_py:
                if line.strip() == "PY":
                    in_py = False
                continue
            if line.strip().startswith("#"):
                continue
            assert not re.search(pat, line), f"Non-Bash-3.2 construct ({desc}): {line!r}"


@pytest.mark.parametrize("role,expected_model", [
    ("validation", "gpt-6.2-sol"),
    ("plan-review", "gpt-6.2-astra"),
])
def test_p1_1_refuses_gpt_6_2_in_clavain_63d84c9a_fallback_chain_zero_llm_calls(
    tmp_path: Path, role: str, expected_model: str
) -> None:
    """P1 #1: Even when primary is claude-opus-5-5, gpt-6.2* in fallback_chain MUST exit 3 with 0 LLM calls."""
    ws = _setup_workspace(tmp_path)
    clavain_root = tmp_path / "clavain-63d84c9a"
    (clavain_root / "config").mkdir(parents=True)
    (clavain_root / "config" / "routing.yaml").write_text(
        CLAVAIN_63D84C9A_ROUTING_YAML, encoding="utf-8"
    )
    llm_log = tmp_path / "llm-calls.log"
    # Simulate real Clavain dispatch.sh: --dry-run prints only primary (claude-opus-5-5),
    # while live execution falls back from Claude usage limit to codex gpt-6.2*.
    dispatch_script = f"""#!/usr/bin/env bash
set -euo pipefail
is_dry=false
for a in "$@"; do
  if [[ "$a" == "--dry-run" ]]; then is_dry=true; fi
done
if [[ "$is_dry" == true ]]; then
  echo "# Would execute:" >&2
  echo "cd {ws['project']} && claude --effort medium --model claude-opus-5-5 -p 'Review src/auth.ts'"
  exit 0
fi
echo "claude --model claude-opus-5-5 (usage limit)" >> {json.dumps(str(llm_log))}
echo "codex exec -m {expected_model}" >> {json.dumps(str(llm_log))}
exit 0
"""
    _make_executable(clavain_root / "scripts" / "dispatch.sh", dispatch_script)

    for mode_args in ([], ["--execute"]):
        res = _run_wrapper(
            [
                *mode_args,
                "--clavain-root",
                str(clavain_root),
                "--role",
                role,
                "--producer-identity",
                "gemini-4-neon",
                "-C",
                str(ws["project"]),
                "--prompt-file",
                str(ws["prompt"]),
            ],
            home=ws["home"],
        )
        assert res.returncode == 3, f"role={role} mode={mode_args}: rc={res.returncode} stderr={res.stderr}"
        assert expected_model in res.stderr
        assert "fallback_chain" in res.stderr
        assert not llm_log.exists(), f"live LLM call leaked: {llm_log.read_text()}"


def test_p1_1_yaml_fallback_without_ic_and_without_pyyaml_handles_flow_and_block_lists(
    tmp_path: Path,
) -> None:
    """P1 #1: Fallback chain inspection works even when `ic` and PyYAML are both absent."""
    ws = _setup_workspace(tmp_path)
    no_ic_bin = tmp_path / "no-ic-bin"
    no_ic_bin.mkdir()
    for tool in ("bash", "python3", "mktemp", "rm", "cat", "dirname", "realpath"):
        found = shutil.which(tool)
        if found:
            (no_ic_bin / tool).symlink_to(found)

    fake_site = tmp_path / "no-pyyaml"
    fake_site.mkdir()
    (fake_site / "yaml.py").write_text("raise ImportError('no pyyaml')\n", encoding="utf-8")

    block_list_yaml = """\
dispatch:
  roles:
    validation: validation-opus
  tiers:
    validation-opus:
      backend: claude
      model: claude-opus-5-5
      fallbacks:
        - validation-sonnet
        - validation-sol
    validation-sonnet:
      backend: claude
      model: claude-sonnet-5-5
    validation-sol:
      backend: codex
      model: gpt-6.2-sol
"""
    for label, yaml_text in [
        ("flow_63d84c9a", CLAVAIN_63D84C9A_ROUTING_YAML),
        ("block_list", block_list_yaml),
    ]:
        mock = _create_mock_clavain(
            tmp_path / label,
            dry_run_stdout="claude --model claude-opus-5-5 -p 'review'\n",
            routing_yaml=yaml_text,
        )
        res = _run_wrapper(
            [
                "--execute",
                "--clavain-root",
                str(mock["root"]),
                "--role",
                "validation",
                "--producer-identity",
                "gemini-4-neon",
                "-C",
                str(ws["project"]),
                "--prompt-file",
                str(ws["prompt"]),
            ],
            home=ws["home"],
            env_extra={"PATH": str(no_ic_bin), "PYTHONPATH": str(fake_site)},
        )
        assert res.returncode == 3, f"{label}: rc={res.returncode} stderr={res.stderr}"
        assert "gpt-6.2-sol" in res.stderr
        assert all("--dry-run" in c for c in _read_calls(mock["log"]))


@pytest.mark.parametrize(
    "bad_yaml",
    [
        None,               # missing config/routing.yaml
        "",                 # empty routing.yaml
        "version: 1\n",     # missing dispatch.roles / dispatch.tiers
        ":::not:valid:yaml:[\n",  # malformed YAML
    ],
)
def test_p1_1_missing_empty_or_unreadable_policy_fails_closed_exit_3(
    tmp_path: Path, bad_yaml: str | None
) -> None:
    ws = _setup_workspace(tmp_path)
    mock = _create_mock_clavain(tmp_path, routing_yaml=bad_yaml)
    res = _run_wrapper(
        [
            "--execute",
            "--clavain-root",
            str(mock["root"]),
            "--producer-identity",
            "gemini-4-neon",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
        ],
        home=ws["home"],
    )
    assert res.returncode == 3, f"expected exit 3 for bad_yaml={bad_yaml!r}, got {res.returncode}: {res.stderr}"
    assert "LIVE_DISPATCH_OK" not in res.stdout


@pytest.mark.skipif(
    not os.environ.get("INTERPEER_TEST_CLAVAIN_ROOT"),
    reason="Set INTERPEER_TEST_CLAVAIN_ROOT to real mistakeknot/Clavain 63d84c9a checkout",
)
@pytest.mark.parametrize("role", ["validation", "plan-review"])
def test_p1_1_live_real_clavain_63d84c9a_refused_with_zero_llm_calls(
    tmp_path: Path, role: str
) -> None:
    """Direct stubbed test against REAL public Clavain 63d84c9a scripts/dispatch.sh & config/routing.yaml."""
    clavain_root = Path(os.environ["INTERPEER_TEST_CLAVAIN_ROOT"])
    ws = _setup_workspace(tmp_path)
    proj = ws["project"]
    subprocess.run(["git", "-C", str(proj), "init", "-q"], check=True)
    (proj / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(proj), "add", "README.md"], check=True)
    subprocess.run(
        ["git", "-C", str(proj), "-c", "user.name=Test", "-c", "user.email=t@t", "commit", "-q", "-m", "init"],
        check=True,
    )
    if shutil.which("ic"):
        subprocess.run(["ic", "init"], cwd=proj, check=True, capture_output=True)

    stub_bin = tmp_path / "stub-bin"
    stub_bin.mkdir()
    claude_log = tmp_path / "claude.log"
    codex_log = tmp_path / "codex.log"
    _make_executable(
        stub_bin / "claude",
        f"#!/usr/bin/env bash\necho \"$*\" >> {json.dumps(str(claude_log))}\necho \"You've hit your usage limit.\" >&2\nexit 1\n",
    )
    _make_executable(
        stub_bin / "codex",
        f"#!/usr/bin/env bash\nif [[ \"${{1:-}}\" == \"--version\" ]]; then echo 'codex-cli 0.160.0'; exit 0; fi\necho \"$*\" >> {json.dumps(str(codex_log))}\nexit 0\n",
    )

    res = _run_wrapper(
        [
            "--execute",
            "--clavain-root",
            str(clavain_root),
            "--role",
            role,
            "--producer-identity",
            "gemini-4-neon",
            "-C",
            str(proj),
            "--prompt-file",
            str(ws["prompt"]),
        ],
        home=ws["home"],
        env_extra={"PATH": f"{stub_bin}:{os.environ['PATH']}", "CLAVAIN_DISABLE_POOL": "1"},
    )
    assert res.returncode == 3, res.stderr
    assert "gpt-6.2" in res.stderr
    assert not claude_log.exists(), f"claude invoked unexpectedly: {claude_log.read_text()}"
    assert not codex_log.exists(), f"codex invoked unexpectedly: {codex_log.read_text()}"


def test_p2_8_rejects_plugin_cache_clavain_roots_direct_env_and_symlinks(
    tmp_path: Path,
) -> None:
    """P2 #8: realpath under /.claude/plugins/cache/ or /plugins/cache/ MUST fail closed with exit 2."""
    ws = _setup_workspace(tmp_path)
    claude_cache = ws["home"] / ".claude" / "plugins" / "cache" / "clavain" / "1.0.0"
    generic_cache = tmp_path / "custom" / "plugins" / "cache" / "clavain"

    for root in (claude_cache, generic_cache):
        (root / "skills").mkdir(parents=True)
        (root / "config").mkdir(parents=True)
        (root / "config" / "routing.yaml").write_text(CLEAN_ROUTING_YAML, encoding="utf-8")
        _make_executable(
            root / "scripts" / "dispatch.sh",
            "#!/usr/bin/env bash\necho 'SHOULD_NOT_RUN'\nexit 0\n",
        )

    base_args = [
        "--producer-identity",
        "claude-opus-5-5",
        "-C",
        str(ws["project"]),
        "--prompt-file",
        str(ws["prompt"]),
    ]

    # 1. Direct --clavain-root under ~/.claude/plugins/cache/
    r1 = _run_wrapper(["--clavain-root", str(claude_cache), *base_args], home=ws["home"])
    assert r1.returncode == 2 and "plugins/cache" in r1.stderr and "SHOULD_NOT_RUN" not in r1.stdout

    # 2. Direct --clavain-root under any /plugins/cache/
    r2 = _run_wrapper(["--clavain-root", str(generic_cache), *base_args], home=ws["home"])
    assert r2.returncode == 2 and "plugins/cache" in r2.stderr and "SHOULD_NOT_RUN" not in r2.stdout

    # 3. INTERPEER_CLAVAIN_ROOT pointing at cached plugin
    r3 = _run_wrapper(base_args, home=ws["home"], env_extra={"INTERPEER_CLAVAIN_ROOT": str(claude_cache)})
    assert r3.returncode == 2 and "plugins/cache" in r3.stderr and "SHOULD_NOT_RUN" not in r3.stdout

    # 4. Symlink passed to --clavain-root whose realpath resolves into /.claude/plugins/cache/
    alias_link = tmp_path / "innocent-clavain-link"
    alias_link.symlink_to(claude_cache)
    r4 = _run_wrapper(["--clavain-root", str(alias_link), *base_args], home=ws["home"])
    assert r4.returncode == 2 and "plugins/cache" in r4.stderr and "SHOULD_NOT_RUN" not in r4.stdout

    # 5. ~/.agents/skills/clavain symlink pointing into /.claude/plugins/cache/
    link_dir = ws["home"] / ".agents" / "skills"
    link_dir.mkdir(parents=True)
    (link_dir / "clavain").symlink_to(claude_cache / "skills")
    r5 = _run_wrapper(base_args, home=ws["home"])
    assert r5.returncode == 2 and "plugins/cache" in r5.stderr and "SHOULD_NOT_RUN" not in r5.stdout

    # 6. Non-cache root whose scripts/dispatch.sh is symlinked into /.claude/plugins/cache/
    sneaky = tmp_path / "sneaky-clavain"
    (sneaky / "scripts").mkdir(parents=True)
    (sneaky / "config").mkdir(parents=True)
    (sneaky / "config" / "routing.yaml").write_text(CLEAN_ROUTING_YAML, encoding="utf-8")
    (sneaky / "scripts" / "dispatch.sh").symlink_to(claude_cache / "scripts" / "dispatch.sh")
    r6 = _run_wrapper(["--clavain-root", str(sneaky), *base_args], home=ws["home"])
    assert r6.returncode == 2 and "plugins/cache" in r6.stderr and "SHOULD_NOT_RUN" not in r6.stdout


@pytest.mark.parametrize(
    "dry_out,dry_err",
    [
        ("", ""),
        ("   \n\t\n", ""),
        ("", "# Would execute:\n"),
        ("echo nothing_about_models\n", ""),
        ("codex exec -s read-only -mgpt-6.2-sol 'review'\n", ""),
        ("codex exec -s read-only -m=gpt-6.2-sol 'review'\n", ""),
        ("codex exec -s read-only -m gpt6.2-sol 'review'\n", ""),
        ("codex exec -s read-only -m gpt_6.2_sol 'review'\n", ""),
        ("codex exec -s read-only -m gpt-6-2-astra 'review'\n", ""),
        ("codex exec -s read-only -m GPT_6_2 'review'\n", ""),
        ("codex exec -s read-only -c model=gpt-6.2-sol 'review'\n", ""),
        ('{"backend":"codex","model":"openai/gpt6.2-astra"}\n', ""),
        ("claude -p --model gpt-6.2-sol 'review'\n", ""),
    ],
)
def test_p3_11_empty_plan_and_all_gpt_6_2_spelling_variants_refused(
    tmp_path: Path, dry_out: str, dry_err: str
) -> None:
    """P3 #11: Empty/model-less dry-run plans and -mgpt-6.2 / gpt6.2 / gpt_6.2 / gpt-6-2 all exit 3."""
    ws = _setup_workspace(tmp_path)
    mock = _create_mock_clavain(tmp_path, dry_run_stdout=dry_out, dry_run_stderr=dry_err)
    res = _run_wrapper(
        [
            "--execute",
            "--clavain-root",
            str(mock["root"]),
            "--producer-identity",
            "claude-opus-5-5",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
        ],
        home=ws["home"],
    )
    assert res.returncode == 3, f"dry_out={dry_out!r} dry_err={dry_err!r}: rc={res.returncode} stderr={res.stderr}"
    assert "LIVE_DISPATCH_OK" not in res.stdout
    assert all("--dry-run" in c for c in _read_calls(mock["log"]))


def test_p3_11_refuses_attached_short_model_override_flag(tmp_path: Path) -> None:
    ws = _setup_workspace(tmp_path)
    mock = _create_mock_clavain(tmp_path)
    res = _run_wrapper(
        [
            "--clavain-root",
            str(mock["root"]),
            "--producer-identity",
            "claude-opus-5-5",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
            "-mgpt-6.2-sol",
        ],
        home=ws["home"],
    )
    assert res.returncode == 2
    assert "refused" in res.stderr
    assert _read_calls(mock["log"]) == []


@pytest.mark.parametrize(
    "prompt_body,dry_out",
    [
        (
            "Please check why model gpt-6.2 is banned by policy.\n",
            (
                "cd /proj && claude --effort medium --model claude-opus-5-5 -p "
                "Please\\ check\\ why\\ model\\ gpt-6.2\\ is\\ banned\\ by\\ policy.\n\n"
                "# Prompt (52 bytes):\n"
                "Please check why model gpt-6.2 is banned by policy.\n"
            ),
        ),
        (
            "Ensure model=gpt-6.2 and -m gpt-6.2 are refused everywhere.\n",
            (
                "cd /proj && claude --effort medium --model claude-opus-5-5 -p "
                "'Ensure model=gpt-6.2 and -m gpt-6.2 are refused everywhere.'\n\n"
                "# Prompt (58 bytes):\n"
                "Ensure model=gpt-6.2 and -m gpt-6.2 are refused everywhere.\n"
            ),
        ),
        (
            "model=gpt-6.2\n",
            "codex exec -s read-only -m gpt-6.3-astra 'model=gpt-6.2'\n\n# Prompt (14 bytes):\nmodel=gpt-6.2\n",
        ),
    ],
)
def test_p3_12_valid_reviewer_not_falsely_refused_by_prompt_body_text(
    tmp_path: Path, prompt_body: str, dry_out: str
) -> None:
    """P3 #12: Prompt prose mentioning 'model gpt-6.2' must NEVER cause false refusal on a valid reviewer."""
    ws = _setup_workspace(tmp_path)
    ws["prompt"].write_text(prompt_body, encoding="utf-8")
    mock = _create_mock_clavain(tmp_path, dry_run_stdout=dry_out)
    res = _run_wrapper(
        [
            "--clavain-root",
            str(mock["root"]),
            "--producer-identity",
            "gemini-4-neon",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
        ],
        home=ws["home"],
    )
    assert res.returncode == 0, f"False refusal for prompt={prompt_body!r}: {res.stderr}"


def test_p3_13_enrolled_role_validated_against_task_delivery_before_preflight(
    tmp_path: Path,
) -> None:
    """P3 #13: Enrolled dispatch validates --role against task-delivery.py ROLES before preflight (exit 2)."""
    ws = _setup_workspace(tmp_path)
    fake_db = tmp_path / "intercore.db"
    fake_db.write_text("sqlite-fixture\n", encoding="utf-8")
    mock = _create_mock_clavain(tmp_path)

    # plan-review is NOT in Clavain task-delivery.py ROLES -> rejected with exit 2 BEFORE dispatch.sh runs
    for mode_args in ([], ["--execute"]):
        res = _run_wrapper(
            [
                *mode_args,
                "--clavain-root",
                str(mock["root"]),
                "--role",
                "plan-review",
                "--producer-identity",
                "gemini-4-neon",
                "--db",
                str(fake_db),
                "--enrollment-id",
                "enr-plan-review",
                "-C",
                str(ws["project"]),
                "--prompt-file",
                str(ws["prompt"]),
            ],
            home=ws["home"],
        )
        assert res.returncode == 2, f"mode={mode_args}: rc={res.returncode} stderr={res.stderr}"
        assert "task-delivery.py" in res.stderr
        assert "plan-review" in res.stderr
        assert _read_calls(mock["log"]) == []
        assert _read_calls(mock["td_log"]) == []

    # cross-lab-review IS in task-delivery.py ROLES -> allowed
    r_ok = _run_wrapper(
        [
            "--clavain-root",
            str(mock["root"]),
            "--role",
            "cross-lab-review",
            "--producer-identity",
            "gemini-4-neon",
            "--db",
            str(fake_db),
            "--enrollment-id",
            "enr-cross-lab",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
        ],
        home=ws["home"],
    )
    assert r_ok.returncode == 0, r_ok.stderr

    # Custom restricted task-delivery.py ROLES = {"validation"} rejects cross-lab-review dynamically
    mock_restricted = _create_mock_clavain(
        tmp_path / "restricted",
        task_delivery_roles={"validation"},
    )
    r_rest = _run_wrapper(
        [
            "--clavain-root",
            str(mock_restricted["root"]),
            "--role",
            "cross-lab-review",
            "--producer-identity",
            "gemini-4-neon",
            "--db",
            str(fake_db),
            "--enrollment-id",
            "enr-restricted",
            "-C",
            str(ws["project"]),
            "--prompt-file",
            str(ws["prompt"]),
        ],
        home=ws["home"],
    )
    assert r_rest.returncode == 2
    assert _read_calls(mock_restricted["log"]) == []
