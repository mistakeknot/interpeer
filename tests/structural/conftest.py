"""Shared fixtures for structural tests (monorepo + standalone CI)."""

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_INTERVERSE = Path(__file__).resolve().parents[3]
_HAS_SHARED = (_INTERVERSE / "_shared").is_dir()

if _HAS_SHARED:
    if str(_INTERVERSE) not in sys.path:
        sys.path.insert(0, str(_INTERVERSE))
    # Fail loudly if _shared is present in the monorepo but broken.
    from _shared.tests.structural.conftest_base import create_structural_fixtures

    fixtures = create_structural_fixtures(PROJECT_ROOT)
    project_root = fixtures["project_root"]
    plugin_json = fixtures["plugin_json"]
    skills_dir = fixtures["skills_dir"]
    commands_dir = fixtures["commands_dir"]
    agents_dir = fixtures["agents_dir"]
    scripts_dir = fixtures["scripts_dir"]
else:
    @pytest.fixture(scope="session")
    def project_root():
        return PROJECT_ROOT

    @pytest.fixture(scope="session")
    def plugin_json(project_root):
        path = project_root / ".claude-plugin" / "plugin.json"
        return json.loads(path.read_text(encoding="utf-8"))

    @pytest.fixture(scope="session")
    def skills_dir(project_root):
        return project_root / "skills"

    @pytest.fixture(scope="session")
    def commands_dir(project_root):
        return project_root / "commands"

    @pytest.fixture(scope="session")
    def agents_dir(project_root):
        return project_root / "agents"

    @pytest.fixture(scope="session")
    def scripts_dir(project_root):
        return project_root / "scripts"
