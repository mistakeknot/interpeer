"""Policy and CI baseline checks for interpeer (mk-f313.8 / mk-ag2s.106)."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path


def test_ci_checks_script_executable_and_valid_bash(project_root: Path):
    ci_script = project_root / "scripts" / "ci-checks.sh"
    assert ci_script.is_file(), "missing scripts/ci-checks.sh"
    assert os.access(ci_script, os.X_OK), "scripts/ci-checks.sh must be executable"
    proc = subprocess.run(
        ["bash", "-n", str(ci_script)],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_skills_require_canonical_validation_dispatch_and_enrolled_delivery(
    project_root: Path,
):
    for rel in (
        "skills/interpeer/SKILL.md",
        "skills/interpeer/SKILL-compact.md",
    ):
        body = (project_root / rel).read_text(encoding="utf-8")
        assert "scripts/dispatch.sh" in body, f"{rel} must reference scripts/dispatch.sh"
        assert "--role validation" in body, f"{rel} must require --role validation"
        assert "--producer-identity" in body, f"{rel} must require --producer-identity"
        assert "scripts/task-delivery.py" in body, f"{rel} must preserve enrolled task-delivery.py route"
        assert "--enrollment-id" in body, f"{rel} must require --enrollment-id for enrolled reviews"
        assert not re.search(r"gpt-5\.2", body, re.IGNORECASE), (
            f"{rel} still contains stale gpt-5.2 pin"
        )
        # Forbidden models may only appear in explicit prohibition text ("never ... gpt-6.2*")
        for line in body.splitlines():
            if re.search(r"gpt-6\.2", line, re.IGNORECASE):
                assert re.search(r"never|forbid", line, re.IGNORECASE), (
                    f"{rel} mentions gpt-6.2 outside an explicit prohibition: {line!r}"
                )


def test_readme_and_plugin_references_have_no_stale_model_pin(project_root: Path):
    for rel in (
        "README.md",
        "skills/interpeer/references/oracle-reference.md",
        "skills/interpeer/references/oracle-troubleshooting.md",
    ):
        text = (project_root / rel).read_text(encoding="utf-8")
        assert not re.search(r"ChatGPT\s+5\.2|gpt-5\.2", text, re.IGNORECASE), (
            f"{rel} still contains stale GPT-5.2 pin"
        )


def test_kimi_manifest_matches_plugin_identity(project_root: Path, plugin_json: dict):
    kimi = json.loads((project_root / "kimi.plugin.json").read_text(encoding="utf-8"))
    assert kimi["name"] == plugin_json["name"]
    assert kimi["version"] == plugin_json["version"]


def test_interpeer_command_loads_engine_skill(project_root: Path):
    cmd = (project_root / "commands" / "interpeer.md").read_text(encoding="utf-8")
    assert "interpeer-engine" in cmd


def test_ci_checks_rejects_missing_or_mismatched_source_sha(project_root: Path):
    # Guarded with timeout + INTERPEER_CI_RUNNING=1 recursion block in ci-checks.sh.
    env_missing = {
        k: v for k, v in os.environ.items() if k not in ("CI_SOURCE_SHA",)
    }
    env_missing["CI"] = "true"
    proc_missing = subprocess.run(
        ["bash", str(project_root / "scripts" / "ci-checks.sh")],
        cwd=str(project_root),
        env=env_missing,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc_missing.returncode == 2
    assert "CI_SOURCE_SHA" in proc_missing.stderr

    env_mismatch = dict(os.environ, CI="true", CI_SOURCE_SHA="0" * 40)
    proc_mismatch = subprocess.run(
        ["bash", str(project_root / "scripts" / "ci-checks.sh")],
        cwd=str(project_root),
        env=env_mismatch,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc_mismatch.returncode == 2
    assert "CI_SOURCE_SHA" in proc_mismatch.stderr


def test_ci_checks_supports_worktrees_and_disables_color_and_external_addopts(project_root: Path):
    # N-7 & N-8: worktree check uses `-e .git`, and pytest ignores external PYTEST_ADDOPTS/color env.
    body = (project_root / "scripts" / "ci-checks.sh").read_text(encoding="utf-8")
    assert "[[ -e .git" in body
    assert "-u PYTEST_ADDOPTS" in body
    assert "--color=no" in body
