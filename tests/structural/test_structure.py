"""Tests for plugin structure (monorepo + standalone CI parity)."""

import os
import sys
from pathlib import Path

_INTERVERSE = Path(__file__).resolve().parents[3]
_HAS_SHARED = (_INTERVERSE / "_shared").is_dir()

if _HAS_SHARED:
    if str(_INTERVERSE) not in sys.path:
        sys.path.insert(0, str(_INTERVERSE))
    # Fail loudly if _shared is present in the monorepo but broken.
    from _shared.tests.structural.test_base import StructuralTests as _BaseStructuralTests
else:
    class _BaseStructuralTests:
        """Full standalone mirror of _shared.tests.structural.test_base.StructuralTests."""

        def test_plugin_json_valid(self, project_root, plugin_json):
            """plugin.json is valid JSON with required fields."""
            for field in ("name", "version", "description", "author"):
                assert field in plugin_json, (
                    f"plugin.json missing required field: {field}"
                )

        def test_plugin_json_skills_match_filesystem(self, project_root, plugin_json):
            """Every skill listed in plugin.json exists on disk with SKILL.md."""
            for skill_path in plugin_json.get("skills", []):
                resolved = project_root / skill_path
                assert resolved.is_dir(), f"Skill dir not found: {skill_path}"
                assert (resolved / "SKILL.md").exists(), (
                    f"Missing SKILL.md in {skill_path}"
                )

        def test_plugin_json_commands_match_filesystem(self, project_root, plugin_json):
            """Every command listed in plugin.json exists on disk."""
            for cmd_path in plugin_json.get("commands", []):
                resolved = project_root / cmd_path
                assert resolved.exists(), f"Command not found: {cmd_path}"

        def test_required_root_files(self, project_root):
            """All required root-level files exist."""
            required = ["CLAUDE.md", "PHILOSOPHY.md", "LICENSE", ".gitignore"]
            for name in required:
                assert (project_root / name).exists(), (
                    f"Missing required file: {name}"
                )

        def test_scripts_executable(self, project_root):
            """All shell scripts are executable."""
            scripts_dir = project_root / "scripts"
            if not scripts_dir.is_dir():
                return
            for script in scripts_dir.glob("*.sh"):
                if script.name.startswith("lib-"):
                    continue
                assert os.access(script, os.X_OK), (
                    f"Script not executable: {script.name}"
                )


class TestStructure(_BaseStructuralTests):
    """Structural tests -- inherits shared base, adds plugin-specific checks."""

    def test_plugin_name(self, plugin_json):
        assert plugin_json["name"] == "interpeer"

    def test_scripts_count(self, project_root):
        """Expected number of scripts."""
        scripts_dir = project_root / "scripts"
        if not scripts_dir.is_dir():
            assert False, "Expected scripts/ directory"
            return
        scripts = sorted(scripts_dir.glob("*.sh"))
        assert len(scripts) == 3, (
            f"Expected 3 scripts, found {len(scripts)}: {[s.name for s in scripts]}"
        )
