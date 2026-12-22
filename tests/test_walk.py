"""Test how dashboards are read."""

from typing import Any

import pytest

from custom_components.dashboard_tools.walk import checksum, entity_ids, relink, walk

TILE = {"type": "tile", "entity": "light.kitchen"}


def test_walk_finds_all_cards() -> None:
    """Test every place at which a card can be."""
    config = {
        "views": [
            {
                "title": "All",
                "badges": ["sensor.outdoor", {"type": "entity"}],
                "header": {"card": TILE},
                "sidebar": {"sections": [{"type": "grid", "cards": [TILE]}]},
                "sections": [
                    {
                        "type": "grid",
                        "cards": [
                            {"type": "vertical-stack", "cards": [TILE, TILE]},
                            {"type": "conditional", "card": TILE},
                            {"type": "custom:tabbed-card", "tabs": [{"card": TILE}]},
                        ],
                    }
                ],
            },
            {"path": "old", "cards": [TILE]},
            "broken",
        ]
    }
    nodes = list(walk(config))
    assert [node.type for node in nodes if node.is_badge] == ["entity", "entity"]
    assert sum(node.type == "tile" for node in nodes) == 7
    inner = next(node for node in nodes if node.parents)
    assert inner.parents[0]["type"] == "vertical-stack"
    assert inner.path[-2:] == ("cards", 0)
    assert {node.view_title for node in nodes} == {"All", "old"}
    # A text as badge is only an entity, and has no other keys.
    assert nodes[0].config == {"type": "entity", "entity": "sensor.outdoor"}


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("light.kitchen", {"light.kitchen"}),
        (
            {"entity": ["light.kitchen", "switch.gone"]},
            {"light.kitchen", "switch.gone"},
        ),
        ("{{ states('light.kitchen') }}", {"light.kitchen"}),
        ('[[[ return states["light.kitchen"].state ]]]', {"light.kitchen"}),
        (
            "{{ expand('light.kitchen, light.other') }}",
            {"light.kitchen", "light.other"},
        ),
        # Something else that looks similar
        ("[[[ return light.brightness > 5 ]]]", set()),
        ("${light.state}", set()),
        ("/local/light.png", set()),
        ("light.kitchen_*", set()),
        ("https://example.com", set()),
        ({"perform_action": "light.toggle"}, set()),
        ({"action": "light.turn_on"}, set()),
    ],
)
def test_entity_ids(content: Any, expected: set[str]) -> None:
    """Test that only entities are found."""
    assert entity_ids(content, frozenset({"light.kitchen", "switch.pump"})) == expected


def test_checksum() -> None:
    """Test that only the content matters."""
    assert checksum({"a": 1, "b": 2}) == checksum({"b": 2, "a": 1})
    assert checksum({"a": 1}) != checksum({"a": 2})


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ({"navigation_path": "/old/kitchen"}, {"navigation_path": "/new/kitchen"}),
        ({"navigation_path": "/old"}, {"navigation_path": "/new"}),
        ({"back_path": "/old/3?edit=1"}, {"back_path": "/new/3?edit=1"}),
        ({"url_path": "/old/x"}, {"url_path": "/new/x"}),
        ({"content": "[Go](/old/kitchen)"}, {"content": "[Go](/new/kitchen)"}),
        ({"navigation_path": "#popup"}, {"navigation_path": "/new/popup"}),
        ({"navigation_path": "/old/home#popup"}, {"navigation_path": "/new/popup"}),
        # Everything else stays.
        ({"navigation_path": "/older/x"}, {"navigation_path": "/older/x"}),
        ({"navigation_path": "kitchen"}, {"navigation_path": "kitchen"}),
        ({"navigation_path": "#other"}, {"navigation_path": "#other"}),
        ({"name": "/old/kitchen"}, {"name": "/old/kitchen"}),
    ],
)
def test_links(before: dict[str, str], after: dict[str, str]) -> None:
    """Test that links lead to the new dashboard."""
    config = {"views": [{"cards": [{"tap_action": before}]}]}
    expected = {"views": [{"cards": [{"tap_action": after}]}]}
    assert relink(config, "old", "new", {"#popup": "/new/popup"}) == expected
