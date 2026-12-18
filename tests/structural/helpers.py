"""Shared helpers for structural tests (monorepo + standalone CI)."""

import sys
from pathlib import Path

_INTERVERSE = Path(__file__).resolve().parents[3]
_HAS_SHARED = (_INTERVERSE / "_shared").is_dir()

if _HAS_SHARED:
    if str(_INTERVERSE) not in sys.path:
        sys.path.insert(0, str(_INTERVERSE))
    # Fail loudly if _shared is present in the monorepo but broken.
    from _shared.tests.structural.helpers import parse_frontmatter
else:
    import yaml

    def parse_frontmatter(path):
        """Parse YAML frontmatter from a markdown file.

        Returns (frontmatter_dict, body_text) or (None, full_text) if no frontmatter.
        """
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---"):
            return None, text
        parts = text.split("---", 2)
        if len(parts) < 3:
            return None, text
        fm = yaml.safe_load(parts[1])
        body = parts[2]
        return fm, body

__all__ = ["parse_frontmatter"]
