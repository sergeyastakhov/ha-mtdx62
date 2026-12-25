"""The live-check checklist covers returning to the config flow."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_checklist_has_the_config_flow_return_scenarios() -> None:
    """mtdx62-connection «Проверка выпуска»: all four return scenarios are present."""
    text = (ROOT / "docs" / "live-check.md").read_text(encoding="utf-8")
    assert "### Мастер настройки" in text
    section = text.split("### Мастер настройки", 1)[1].split("\n### ", 1)[0]
    for phrase in ("Повтор после отказа", "Перезагрузка страницы", "«Назад»", "другом окне"):
        assert phrase in section
    rows = [line for line in section.splitlines() if line.startswith("| ") and "---" not in line]
    assert len(rows) == 5
    assert all(line.count("|") == 3 and line.split("|")[2].strip() for line in rows)
