"""The declared minimum Home Assistant version is the one the tests run on."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.const import __version__ as installed_version

ROOT = Path(__file__).resolve().parents[1]
HACS = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))


def test_declared_minimum_is_the_tested_version() -> None:
    """A minimum is declared only when the test stack installs that version."""
    assert HACS["homeassistant"] == installed_version, (
        f"hacs.json declares Home Assistant {HACS['homeassistant']}, "
        f"the test stack installs {installed_version}"
    )
