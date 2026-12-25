"""User-facing texts stay in step across the source and shipped languages."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "mtdx62"
SHIPPED = ("translations/en.json", "translations/ru.json")
PLACEHOLDER = re.compile(r"{(\w+)}")


def _load(name: str) -> dict[str, Any]:
    return json.loads((COMPONENT / name).read_text(encoding="utf-8"))


def _flatten(node: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for key, value in node.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            flat.update(_flatten(value, path))
        else:
            flat[path] = value
    return flat


def test_translation_keys_match() -> None:
    """Every shipped language carries the keys of the source strings."""
    reference = _flatten(_load("strings.json"))
    for name in SHIPPED:
        assert set(_flatten(_load(name))) == set(reference), name


def test_translation_placeholders_match() -> None:
    """A placeholder added to one file must exist in every file."""
    reference = _flatten(_load("strings.json"))
    for name in SHIPPED:
        shipped = _flatten(_load(name))
        mismatched = [
            key
            for key, text in reference.items()
            if isinstance(text, str)
            and isinstance(shipped[key], str)
            and set(PLACEHOLDER.findall(text)) != set(PLACEHOLDER.findall(shipped[key]))
        ]
        assert not mismatched, f"{name}: placeholders differ in {mismatched}"


@pytest.mark.parametrize(
    ("name", "phrases"),
    [
        pytest.param(
            "strings.json",
            ("register", "selected model", "address on the bus", "link settings"),
            id="source",
        ),
        pytest.param(
            "translations/en.json",
            ("register", "selected model", "address on the bus", "link settings"),
            id="english",
        ),
        pytest.param(
            "translations/ru.json",
            ("регистр", "выбранную модель", "адрес на шине", "параметры связи"),
            id="russian",
        ),
    ],
)
def test_the_refusal_names_the_register_and_what_to_check(
    name: str, phrases: tuple[str, ...]
) -> None:
    """mtdx62-connection «Отказ проверки называется отказом»: the text guides the user."""
    text = _load(name)["config"]["error"]["device_rejected_check"].lower()
    assert "{register}" in text
    assert "{link}" in text
    for phrase in phrases:
        assert phrase in text, f"{name}: {phrase} is not named"


def test_silence_is_not_described_as_a_refusal() -> None:
    """mtdx62-connection «Молчание»: the unreachable message must not claim a refusal."""
    for name, word in (("translations/en.json", "refus"), ("translations/ru.json", "отказ")):
        text = _load(name)["config"]["error"]["cannot_connect"].lower()
        assert word not in text
