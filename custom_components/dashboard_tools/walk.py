"""Go through all cards of a dashboard."""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
import hashlib
import json
import re
from typing import Any

from .rules import Config

type Path = tuple[str | int, ...]

_CARD_LISTS = ("cards", "elements")
_CARD_KEYS = ("card", "header", "footer", "else")
# Not a part of a longer text such as "/local/image.png" or "sensor.plug_*"
_ENTITY_ID = re.compile(r"(?<![\w./*-])([a-z_]+\.[a-z0-9_]+)(?![\w.(*/-])")
# Templates and scripts also contain names such as "person.name".
_CODE = ("{{", "{%", "[[[", "${")
_QUOTES = ("'", '"', "`")


@dataclass(frozen=True, slots=True)
class Node:
    """A card or a badge at its place in the dashboard."""

    path: Path
    config: Config
    # Number and title of the view
    view: int
    view_title: str
    # Cards around this one, starting with the outermost one
    parents: tuple[Config, ...] = ()
    is_badge: bool = False

    @property
    def type(self) -> str:
        """Return the type of the card."""
        return str(self.config.get("type", "entity" if self.is_badge else ""))

    @property
    def title(self) -> str:
        """Return something by which the user recognizes the card."""
        for key in ("title", "heading", "name", "primary", "entity", "area"):
            value = self.config.get(key)
            if value and isinstance(value, str):
                return value
        inner = self.config.get("card")
        if isinstance(inner, dict):
            for key in ("title", "name", "heading"):
                if isinstance(value := inner.get(key), str) and value:
                    return value
        return ""


def checksum(config: Any) -> str:
    """Return a checksum of a configuration, independent of the order of its keys."""
    text = json.dumps(config, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def view_title(view: Config, index: int) -> str:
    """Return the name of a view as the frontend shows it."""
    return str(view.get("title") or view.get("path") or index + 1)


def walk(config: Config) -> Iterator[Node]:
    """Yield all cards and badges, outer ones before the inner ones."""
    for index, view in enumerate(config.get("views", ())):
        if not isinstance(view, dict):
            continue
        title = view_title(view, index)
        for path, item, is_badge in _view_items(view, ("views", index)):
            node = Node(path, item, index, title, (), is_badge)
            yield node
            if not is_badge:
                yield from _inner(node)


def _view_items(view: Config, path: Path) -> Iterator[tuple[Path, Config, bool]]:
    """Yield the outermost cards and badges of a view."""
    for key in ("badges", "cards"):
        for number, item in enumerate(view.get(key) or ()):
            if key == "badges" and isinstance(item, str):
                item = {"type": "entity", "entity": item}
            if isinstance(item, dict):
                yield (*path, key, number), item, key == "badges"
    for key in ("header", "footer"):
        if isinstance(part := view.get(key), dict) and isinstance(
            card := part.get("card"), dict
        ):
            yield (*path, key, "card"), card, False
    for number, section in enumerate(view.get("sections") or ()):
        if isinstance(section, dict):
            yield from _view_items(section, (*path, "sections", number))
    if isinstance(sidebar := view.get("sidebar"), dict):
        yield from _view_items(sidebar, (*path, "sidebar"))


def _inner(node: Node) -> Iterator[Node]:
    """Yield the cards inside of a card."""
    parents = (*node.parents, node.config)
    for path, card in children(node.config):
        inner = Node((*node.path, *path), card, node.view, node.view_title, parents)
        yield inner
        yield from _inner(inner)


def own(card: Config) -> Config:
    """Return a card without the cards inside of it."""
    return {
        key: value
        for key, value in card.items()
        if key not in ("cards", "card", "else", "tabs")
    }


def children(card: Config) -> Iterator[tuple[Path, Config]]:
    """Yield the cards which are directly inside of another one."""
    for key in _CARD_LISTS:
        items = card.get(key)
        if isinstance(items, list):
            for number, item in enumerate(items):
                if isinstance(item, dict) and "type" in item:
                    yield (key, number), item
    for key in _CARD_KEYS:
        item = card.get(key)
        if isinstance(item, dict) and "type" in item:
            yield (key,), item
    # Tabs of other cards: [{attributes: …, card: …}]
    tabs = card.get("tabs")
    if isinstance(tabs, list):
        for number, tab in enumerate(tabs):
            if isinstance(tab, dict) and isinstance(tab.get("card"), dict):
                yield ("tabs", number, "card"), tab["card"]


def get(config: Any, path: Path) -> Any:
    """Return the part of a configuration at a path."""
    for key in path:
        config = config[key]
    return config


def relink(
    content: Any, source: str, target: str, anchors: Mapping[str, str] | None = None
) -> Any:
    """Lead all links to the new dashboard instead of the old one.

    The anchors belong to pop-ups which are a view now.
    """
    if isinstance(content, dict):
        return {
            key: _link(value, source, target, anchors or {})
            if key in _LINKS and isinstance(value, str)
            else relink(value, source, target, anchors)
            for key, value in content.items()
        }
    if isinstance(content, list):
        return [relink(item, source, target, anchors) for item in content]
    if isinstance(content, str) and source and target:
        # Links in texts look like this: [Kitchen](/dashboard/kitchen)
        return content.replace(f"](/{source}/", f"](/{target}/")
    return content


def _link(path: str, source: str, target: str, anchors: Mapping[str, str]) -> str:
    """Return the new address of a link."""
    _, mark, anchor = path.partition("#")
    if mark and f"#{anchor}" in anchors:
        return anchors[f"#{anchor}"]
    start = f"/{source}"
    if source and target and re.match(rf"{re.escape(start)}(?=[/?#]|$)", path):
        return f"/{target}{path.removeprefix(start)}"
    return path


def strings(content: Any, path: Path = ()) -> Iterator[tuple[Path, str]]:
    """Yield all texts with their paths."""
    if isinstance(content, str):
        yield path, content
    elif isinstance(content, dict):
        for key, value in content.items():
            yield from strings(value, (*path, key))
    elif isinstance(content, Sequence):
        for number, value in enumerate(content):
            yield from strings(value, (*path, number))


def entity_ids(content: Any, known: Sequence[str] | frozenset[str] = ()) -> set[str]:
    """Return all entities which are mentioned anywhere.

    An address or a file name can look like an entity ID, so only names with a known
    domain are returned if some entities are given.
    """
    domains = {item.partition(".")[0] for item in known}
    result = set()
    for path, text in strings(content):
        if path and path[-1] in _NO_ENTITY:
            continue
        is_code = any(mark in text for mark in _CODE)
        for match in _ENTITY_ID.finditer(text):
            found = match[1]
            around = (text[match.start() - 1 : match.start()], text[match.end() :][:1])
            if is_code and not any(mark in _QUOTES for mark in around):
                continue
            if found in known or not domains or found.partition(".")[0] in domains:
                result.add(found)
    return result


_LINKS = ("back_path", "navigation_path", "url_path")
# Keys whose values look like entity IDs, but are something else
_NO_ENTITY = {
    "action",
    "image",
    "navigation_path",
    "perform_action",
    "service",
    "type",
    "url",
    "url_path",
}
