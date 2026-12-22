"""Test the files with the knowledge about cards."""

from collections.abc import Iterator
import json
from typing import Any

import pytest

from custom_components.dashboard_tools.rules import (
    FAMILIES,
    FOLDER,
    CardRule,
    Deprecation,
    is_since,
)

from .builders import RULES

PROPERTIES = {
    *("entity", "area", "name", "icon", "color", "content", "text"),
    *("picture", "vertical", "hide_state", "features_position", "path", "badges"),
    *("subtitle", "hide_icon", "show_name"),
    *("tap", "hold", "double_tap", "icon_tap", "icon_hold", "icon_double_tap"),
}


def all_rules() -> Iterator[CardRule]:
    """Yield the rules of all families."""
    for family in RULES.families.values():
        yield from family.cards.values()
        yield from family.badges.values()


@pytest.mark.parametrize("name", [*FAMILIES, "cards"])
def test_files_are_sorted_and_complete(name: str) -> None:
    """Test that changes of a file stay small."""
    content = json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))
    for item in content["cards"].values():
        for key in ("keys", "lost"):
            assert item.get(key, []) == sorted(item.get(key, []))


def test_every_family_has_versions() -> None:
    """Test that a user can see for which version the rules are made."""
    for family in RULES.families.values():
        assert family.fits(family.checked_version), family.key
        assert not family.newer(family.checked_version)
        assert family.newer("9999.1.0")
        assert family.fits(None) is None
        assert family.checked_date.startswith("202")
        assert family.repository.count("/") == 1


def test_known_properties_and_keys() -> None:
    """Test that a rule only mentions keys which the card has."""
    for rule in all_rules():
        assert set(rule.map) <= PROPERTIES, rule.type
        keys = rule.keys or frozenset()
        for spec in rule.map.values():
            key = spec if isinstance(spec, str) else spec["key"]
            assert key.partition(".")[0] in {*keys, *rule.match}, (rule.type, key)
        assert set(rule.defaults) <= keys | RULES.common_keys, rule.type
        assert rule.lost <= keys, rule.type


def test_every_domain_has_a_card() -> None:
    """Test that every entity can be shown by every family."""
    for family in RULES.families.values():
        kinds = {rule.kind for rule in family.cards.values()}
        assert {"entity", "heading"} <= kinds
        assert any(
            rule.suits("some_future_domain") and rule.kind == "entity"
            for rule in family.cards.values()
        ), family.key


def test_deprecations_have_a_source() -> None:
    """Test that nothing is called deprecated without a proof."""

    def places(item: Deprecation) -> Any:
        return item.cards or item.badges or item.actions

    assert RULES.all_deprecated
    for item in RULES.all_deprecated:
        assert item.source.startswith("https://github.com/"), item.key
        assert places(item), item.key
        assert item.use, item.key


def test_versions() -> None:
    """Test the comparison of versions."""
    assert is_since("2027.1.0", "2027.1")
    assert is_since("2027.1.0b1", "2027.1")
    assert is_since("v5.0", "5.0.0")
    assert not is_since("2026.12.3", "2027.1")
    assert not is_since(None, "2027.1")
    assert not is_since("no version", "2027.1")
