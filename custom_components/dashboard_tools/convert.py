"""Rebuild a dashboard with the cards of another family."""

from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import Any

from homeassistant.util import slugify

from .const import Letter
from .decisions import Decision, Decisions, Option, Place, places_of
from .neutral import (
    SEPARATOR,
    Item,
    Written,
    as_list,
    is_template,
    name_template,
    read,
    sub_buttons,
    write,
)
from .rooms import (
    alert_icon,
    alert_template,
    alerts_of,
    room_alerts,
    room_values,
    sensor_of,
)
from .rules import CardRule, Config, Rules
from .small import READ, WRITE, WRITE_VIEW_BADGE, read_view_badge
from .snapshot import Entity, Snapshot
from .walk import Node, entity_ids, relink, view_title

NATIVE, MUSHROOM, BUBBLE = "native", "mushroom", "bubble"
BUBBLE_TYPE = "custom:bubble-card"

# What a room shows, and the controls of its cards
_ROOM_DOMAINS: dict[str, tuple[str, ...]] = {
    "light": ("light-brightness",),
    "cover": ("cover-open-close",),
    "climate": ("target-temperature",),
    "media_player": ("media-player-playback",),
    "fan": ("fan-speed",),
    "switch": (),
    "vacuum": ("vacuum-commands",),
}
_ROOM_SENSORS = ("temperature", "humidity")
# Keys of the native card of a room which are converted, or mentioned as a loss
_ROOM_KEYS = {"alert_classes", "display_type", "sensor_classes", "show_camera"}
_TOGGLES = {
    "automation",
    "fan",
    "group",
    "humidifier",
    "input_boolean",
    "light",
    "siren",
    "switch",
}
# Rows of an entities card which are not an entity
_SPECIAL_ROWS = {"divider", "section"}
_ACTION_KEYS = ("tap_action", "hold_action", "double_tap_action")
# Keys of a row with small buttons which are converted
_ROW_KEYS = ("type", "chips", "alignment", "sub_button", "hide_main_background")


@dataclass(slots=True)
class Result:
    """The new dashboard, and everything the report needs."""

    config: Config = field(default_factory=dict)
    decisions: list[Decision] = field(default_factory=list)
    # Number of cards and badges in the source, by what happened to them
    converted: int = 0
    kept: dict[str, int] = field(default_factory=dict)
    # Property or key, and the cards which had it
    lost: dict[str, list[Place]] = field(default_factory=dict)
    changed: dict[str, list[Place]] = field(default_factory=dict)
    unknown: dict[str, list[Place]] = field(default_factory=dict)
    # Entities which are not there any more, and the cards which had them
    missing_entities: dict[str, list[Place]] = field(default_factory=dict)


class Converter:
    """Convert all views. The source is only read."""

    def __init__(
        self,
        rules: Rules,
        family: str,
        snapshot: Snapshot,
        choices: Mapping[str, str],
        *,
        source_path: str = "",
        target_path: str = "",
        alerts_title: str = "Alerts",
    ) -> None:
        """Initialize. The title belongs to the warnings of all rooms."""
        self._rules = rules
        self._family = family
        self._snapshot = snapshot
        self._decisions = Decisions(choices)
        self._paths = (source_path, target_path)
        self._views: list[Config] = []
        self._source: Config = {}
        self._new_views: list[Config] = []
        self._links: dict[str, str] = {}
        self._result = Result()
        self._alerts_title = alerts_title
        # Warnings of the rooms, by the view with the cards for these rooms
        self._alerts: dict[int, dict[str, Entity]] = {}
        self._alerts_shown = ""

    def run(self, source: Config) -> Result:
        """Convert a dashboard."""
        self._source = deepcopy(source)
        self._views = [
            view for view in self._source.get("views", ()) if isinstance(view, dict)
        ]
        views = [self._view(view, index) for index, view in enumerate(self._views)]
        self._show_alerts(views)
        config = {**self._source, "views": [*views, *self._new_views]}
        self._result.config = relink(config, *self._paths, self._links)
        self._result.decisions = list(self._decisions.items.values())
        known = frozenset(self._snapshot.entities)
        missing = (entity_ids(source, known) & known) - entity_ids(
            self._result.config, known
        )
        self._result.missing_entities = places_of(source, sorted(missing))
        return self._result

    # Views

    def _view(self, view: Config, index: int) -> Config:
        """Convert a view, its layout stays the same."""
        node = Node(("views", index), {}, index, view_title(view, index))
        result = {
            key: value
            for key, value in view.items()
            if key not in ("badges", "cards", "sections")
        }
        badges, bar = self._badges(view.get("badges"), node, "sections" in view)
        if "sections" in view:
            sections = [
                self._section(section, node)
                if isinstance(section, dict) and "strategy" not in section
                else section
                for section in view["sections"] or ()
            ]
            if bar:
                span = view.get("max_columns", 4)
                sections.insert(0, {"type": "grid", "column_span": span, "cards": bar})
            result["sections"] = sections
        if "cards" in view:
            result["cards"] = self._cards(view["cards"], node, together=True)
        for key in ("header", "footer"):
            part = view.get(key)
            if isinstance(part, dict) and isinstance(card := part.get("card"), dict):
                result[key] = {**part, "card": self._single(card, node)}
        if isinstance(sidebar := view.get("sidebar"), dict):
            result["sidebar"] = {
                **sidebar,
                "sections": [
                    self._section(section, node)
                    for section in sidebar.get("sections") or ()
                ],
            }
        if badges:
            result["badges"] = badges
        return result

    def _section(self, section: Config, node: Node) -> Config:
        """Convert a section."""
        return {**section, "cards": self._cards(section.get("cards"), node)}

    def _cards(self, cards: Any, node: Node, *, together: bool = False) -> list[Config]:
        """Convert a list of cards. One card can become several ones, or none.

        In a section they simply follow each other. In all other places, they would be
        spread over several columns, so they have to be kept together.
        """
        result: list[Config] = []
        for card in cards or ():
            parts = self._card(card, node) if isinstance(card, dict) else [card]
            for new in _stacked(parts) if together else parts:
                if self._family == NATIVE and _continues(result, new):
                    result[-1] = {**result[-1], "badges": new["badges"]}
                else:
                    result.append(new)
        return result

    def _single(self, card: Config, node: Node) -> Config:
        """Convert a card at a place for exactly one."""
        cards = self._card(card, node)
        return (
            cards[0] if len(cards) == 1 else {"type": "vertical-stack", "cards": cards}
        )

    # Cards

    def _card(self, card: Config, view: Node) -> list[Config]:
        """Convert a card."""
        node = Node((), card, view.view, view.view_title)
        rule = self._rules.card(card)
        if rule is None or rule.kind is None:
            return self._keep(node)
        if rule.kind == "container":
            return self._container(node, rule)
        if rule.kind == "filter":
            return self._filter(node, rule)
        if rule.family == self._family or rule.kind == "empty":
            return self._keep(node, count=False)
        convert: dict[str, Callable[[Node, CardRule], list[Config]]] = {
            "area": self._entity,
            "chips": self._chips,
            "entity": self._entity,
            "heading": self._heading,
            "list": self._list,
            "popup": self._popup,
            "template": self._entity,
        }
        return convert[rule.kind](node, rule)

    def _keep(self, node: Node, *, count: bool = True) -> list[Config]:
        """Use a card as it is."""
        if count:
            self._count_kept(node.type)
        return [node.config]

    def _container(self, node: Node, rule: CardRule) -> list[Config]:
        """Convert the cards inside of a card."""
        result = dict(node.config)
        key = rule.children or "cards"
        content = node.config.get(key)
        if key == "tabs":
            result[key] = [
                {**tab, "card": self._single(tab["card"], node)}
                if isinstance(tab, dict) and isinstance(tab.get("card"), dict)
                else tab
                for tab in content or ()
            ]
        elif isinstance(content, dict):
            result[key] = self._single(content, node)
        elif isinstance(content, list):
            stack = node.type == "vertical-stack"
            cards = result[key] = self._cards(content, node, together=not stack)
            if stack and len(cards) == 1 < len(content) and "title" not in result:
                # A heading and its small buttons are a single card now.
                del result[key]
                return [{**result, **cards[0]}]
        return [result]

    def _filter(self, node: Node, rule: CardRule) -> list[Config]:
        """Keep a filter, and convert the cards it creates."""
        config = deepcopy(node.config)
        converted = False
        for include in _includes(config):
            options = include.get("options")
            if not isinstance(options, dict) or "type" not in options:
                continue
            if (new := self._filter_options(options, include)) is not None:
                include["options"] = new
                converted = True
        inner = config.get("card")
        if isinstance(inner, dict) and (inner.get("card") or inner.get("cards")):
            config["card"] = self._single(inner, node)
        if converted:
            self._result.converted += 1
            return [config]
        return self._keep(node)

    def _filter_options(self, options: Config, include: Config) -> Config | None:
        """Convert the card a filter uses for every entity."""
        rule = self._rules.card(options)
        if rule is None or rule.kind != "entity" or rule.family == self._family:
            return None
        domain = include.get("domain")
        entity = f"{domain if isinstance(domain, str) else 'sensor'}.any"
        item = read({**options, "entity": entity}, rule, self._rules)
        written = self._write(item)
        if written.lost or "sub_button" in written.config:
            # Without a fixed entity, these controls cannot be created.
            return None
        return {key: value for key, value in written.config.items() if key != "entity"}

    def _entity(self, node: Node, rule: CardRule) -> list[Config]:
        """Convert a card for one entity."""
        attributes = self._snapshot.attributes(str(node.config.get("entity")))
        item = read(node.config, rule, self._rules, attributes)
        self._drop_usual_icon(item)
        if item.kind == "area" or (item := self._room_button(item)).kind == "area":
            return self._area(node, item)
        if item.kind == "template" or (
            rule.family != MUSHROOM and _is_calculated(node.config, item)
        ):
            return self._template(node, self._nearest(item))
        self._remember(item, node)
        if not item.entity:
            return self._without_entity(node, item)
        written = self._write(item)
        small = self._read_small(item.values.get("buttons", ()), rule, node)
        if small:
            written.lost.append("buttons")
        written.lost.extend(item.functions)
        if not written.lost:
            self._result.converted += 1
            self._note(written, node)
            return [written.config]
        return self._partly(node, item, written, small)

    def _drop_usual_icon(self, item: Item) -> None:
        """Forget an icon which only repeats the one of the entity."""
        if item.entity and item.values.get("icon") == self._snapshot.icon(item.entity):
            item.values.pop("icon", None)

    def _write(self, item: Item) -> Written:
        """Return the best card for an entity."""
        attributes = self._snapshot.attributes(item.entity)
        icon = self._snapshot.icon(item.entity)
        candidates = [
            write(item, rule, attributes, icon, self._snapshot.language)
            for rule in self._rules.families[self._family].cards.values()
            if rule.kind in ("entity", "template") and rule.suits(item.domain)
        ]
        # A special card comes before a general one with the same abilities.
        best = min(candidates, key=lambda written: len(written.lost))
        if self._family == BUBBLE:
            _finish_bubble(best, item)
        return best

    def _partly(
        self, node: Node, item: Item, written: Written, small: list[Item]
    ) -> list[Config]:
        """Ask what to do if something would be missing."""
        extra = Item("entity", {"entity": item.entity}, common=dict(item.common))
        for part in written.lost:
            feature = part.removeprefix("feature:")
            extra.features.extend(
                item_feature
                for item_feature in item.features
                if item_feature.get("type") == feature
            )
        cards = [written.config]
        lost = [
            part
            for part in written.lost
            if part != "buttons" and not part.startswith("feature:")
        ]
        if extra.features:
            tile = write(extra, self._rules.families[NATIVE].cards["tile"], {}).config
            # Only the control, the other card already shows everything else.
            cards.append(tile | {"hide_state": True, "features_position": "bottom"})
        if small:
            parts, notes = self._write_small(small)
            cards.append({**self._row(parts), **item.common})
            lost.extend(notes.lost)
        options = [Option("without", [written.config], lost=written.lost)]
        if len(cards) > 1:
            options.append(Option("extra", cards, lost=lost))
        options.append(Option("original", [node.config]))
        first = written.lost[0]
        chosen = self._decisions.choose(
            f"partly_{slugify(first)}",
            "partly",
            options,
            Place.of(node),
            recommended=len(options) - 1,
            missing=first.partition(" (")[0],
        )
        return self._use(chosen, node, written)

    def _count(self, chosen: Option, node: Node) -> None:
        """Count a card, depending on the answer."""
        if chosen.key == "original":
            self._count_kept(node.type)
        else:
            self._result.converted += 1

    def _count_kept(self, kind: str, number: int = 1) -> None:
        """Count cards or badges which stay as they are."""
        self._result.kept[kind] = self._result.kept.get(kind, 0) + number

    def _template(self, node: Node, nearest: Config | None) -> list[Config]:
        """Ask what to do with a card whose content is calculated."""
        options = [Option("original", [node.config])]
        if nearest is not None:
            options.append(Option("nearest", [nearest], lost=["template"]))
        options.append(Option("omit", [], lost=["card"]))
        chosen = self._decisions.choose(
            f"template_{slugify(node.type)}",
            "template",
            options,
            Place.of(node),
            card=node.type,
        )
        return self._use(chosen, node, Written({}))

    def _nearest(self, item: Item, subtitle: Any = None) -> Config | None:
        """Return the most similar card without templates."""
        values = {
            key: value
            for key, value in item.values.items()
            if key not in ("primary", "secondary") and not is_template(value)
        }
        if area := values.pop("area", None):
            simple = Item("area", {"area": area}, item.features, item.common)
            return write(simple, self._rules.families[NATIVE].cards["area"], {}).config
        plain = Item("entity", values, item.features, item.common)
        if plain.entity:
            return self._write(plain).config
        if item.kind == "heading":
            texts = [f"## {item.values.get('name') or ''}", subtitle]
        else:
            texts = [item.values.get("primary"), item.values.get("secondary")]
        content = "\n\n".join(str(text) for text in texts if text and text != "## ")
        if not content or "[[[" in content:
            return None
        return {"type": "markdown", "content": content, **item.common}

    def _without_entity(self, node: Node, item: Item) -> list[Config]:
        """Convert a button which only does something."""
        values = item.values
        actions = {
            key: values[name]
            for name, key in zip(
                ("tap", "hold", "double_tap"), _ACTION_KEYS, strict=True
            )
            if name in values
        }
        name, icon, text = values.get("name"), values.get("icon"), values.get("text")
        if values.get("buttons"):
            self._add(self._result.lost, "buttons", node)
        if self._family == NATIVE:
            card = {
                "type": "shortcut",
                "label": name,
                "description": text,
                "icon": icon,
                "color": values.get("color"),
                **actions,
            }
        elif self._family == MUSHROOM:
            card = {
                "type": "custom:mushroom-template-card",
                "primary": name_template(name) if name else None,
                "secondary": text,
                "icon": icon,
                "color": values.get("color"),
                **actions,
            }
        else:
            card = {
                "type": BUBBLE_TYPE,
                "card_type": "button",
                "button_type": "name",
                "name": name,
                "icon": icon,
                "button_action": actions,
            }
        self._result.converted += 1
        return [{**{k: v for k, v in card.items() if v}, **item.common}]

    # Headings and badges

    def _heading(self, node: Node, rule: CardRule) -> list[Config]:
        """Convert a heading with its badges."""
        item = read(node.config, rule, self._rules)
        badges = as_list(item.values.pop("badges", None))
        if rule.family == BUBBLE:
            badges = sub_buttons(node.config)
        subtitle = node.config.get("subtitle") if rule.family == MUSHROOM else None
        if self._family == NATIVE and is_template([item.values.get("name"), subtitle]):
            return self._template(node, self._nearest(item, subtitle))
        self._remember(item, node)
        small = self._read_small(badges, rule, node)
        if self._family == BUBBLE and (tap := item.values.pop("tap", None)):
            # The heading itself has no action, but a small button has one.
            small.append(Item("badge", {"icon": "mdi:chevron-right", "tap": tap}))
        titles = [self._title(item)]
        if subtitle:
            extra = self._title(Item("heading", {"name": subtitle, "subtitle": True}))
            titles = [*(titles if item.values.get("name") else []), extra]
        cards = [title.config for title in titles]
        parts, notes = self._write_small(small)
        notes = _merged([*titles, notes])
        if not parts:
            return self._ask_small(node, cards, notes)
        if self._family == NATIVE:
            cards[0] = {**cards[0], "badges": parts}
            return self._ask_small(node, cards, notes)
        if self._family == BUBBLE:
            cards[0] = {**cards[0], "sub_button": {"main": parts}}
            return self._ask_small(node, cards, notes)
        options = [
            Option("without", cards, lost=["badges"]),
            Option("extra", [*cards, self._row(parts)], lost=notes.lost),
            Option("original", [node.config]),
        ]
        chosen = self._decisions.choose(
            "heading_badges", "heading_badges", options, Place.of(node), recommended=1
        )
        return self._use(chosen, node, notes)

    def _title(self, item: Item) -> Written:
        """Return a heading."""
        cards = self._rules.families[self._family].cards.values()
        rule = next(rule for rule in cards if rule.kind == "heading")
        written = write(item, rule, {})
        config = written.config
        if self._family == MUSHROOM and item.values.get("subtitle"):
            config["subtitle"] = config.pop("title", "")
            if "title_tap_action" in config:
                config["subtitle_tap_action"] = config.pop("title_tap_action")
        return written

    def _badges(
        self, badges: Any, node: Node, has_sections: bool
    ) -> tuple[list[Any], list[Config]]:
        """Convert the badges of a view. Return new badges, and a card with them."""
        badges = list(badges or ())
        configs = [
            {"type": "entity", "entity": badge, "show_name": True}
            if isinstance(badge, str)
            else badge
            for badge in badges
        ]
        families = [
            rule.family
            if isinstance(badge, dict) and (rule := self._rules.badge(badge))
            else None
            for badge in configs
        ]
        items = [
            read_view_badge(badge, self._rules) if isinstance(badge, dict) else None
            for badge in configs
        ]
        if not badges or all(family == self._family for family in families):
            return badges, []
        if self._family == BUBBLE:
            if has_sections:
                return self._badge_bar(badges, items, node)
            # Here, a card is only as wide as one of the columns.
            self._count_kept("badge", len(badges))
            return badges, []
        result = []
        for badge, item, family in zip(badges, items, families, strict=True):
            if family == self._family:
                result.append(badge)
                continue
            written = None
            if item is not None:
                self._drop_usual_icon(item)
                written = WRITE_VIEW_BADGE[self._family](item, self._snapshot)
            if item is None or written is None or written.lost:
                # Nothing similar exists, or it could show less than before.
                self._count_kept("badge")
                result.append(badge)
                continue
            place = Node(node.path, configs[len(result)], node.view, node.view_title)
            self._remember(item, place)
            self._note(written, place)
            self._result.converted += 1
            result.append(written.config)
        return result, []

    def _badge_bar(
        self, badges: list[Any], items: list[Item | None], node: Node
    ) -> tuple[list[Any], list[Config]]:
        """Ask if a bar with small buttons replaces the badges of a view."""
        known = [item for item in items if item is not None]
        if len(known) < len(items):
            # Special badges, for example with a filter
            self._count_kept("badge", len(badges))
            return badges, []
        parts, notes = self._write_small(known)
        bar = self._row(parts, "center") | {"grid_options": {"columns": "full"}}
        chosen = self._decisions.choose(
            "badges",
            "badges",
            [Option("bar", [bar], lost=notes.lost), Option("original", [])],
            Place(node.view_title, "badges"),
            recommended=int(bool(notes.lost)),
            card=self._rules.families[self._family].name,
        )
        if chosen.key == "original":
            self._count_kept("badge", len(badges))
            return badges, []
        place = Node(node.path, {"type": "badges"}, node.view, node.view_title)
        for item in known:
            self._remember(item, place)
        self._note(notes, place)
        self._result.converted += len(known)
        return [], [bar]

    def _chips(self, node: Node, rule: CardRule) -> list[Config]:
        """Convert a row of small buttons."""
        config = node.config
        if rule.family == BUBBLE:
            buttons = sub_buttons(config)
            groups = as_list(_part(config.get("sub_button"), "bottom"))
            alignment = _part(groups[0], "justify_content") if groups else None
        else:
            chips = as_list(config.get("chips"))
            # Spaces are not necessary, every family has its own alignment.
            buttons = [chip for chip in chips if _part(chip, "type") != "spacer"]
            alignment = config.get("alignment")
        items = self._read_small(buttons, rule, node)
        for key in config:
            if key in self._rules.common_keys or key in _ROW_KEYS or key in rule.match:
                continue
            notes = self._result.changed
            if key not in (rule.keys or ()) and key not in self._rules.extension_keys:
                notes = self._result.unknown
            self._add(notes, key, node)
        parts, written = self._write_small(items)
        common = {
            key: value
            for key, value in config.items()
            if key in self._rules.common_keys and key != "type"
        }
        card = {**self._row(parts, str(alignment or "")), **common}
        return self._ask_small(node, [card], written)

    def _row(self, parts: list[Config], alignment: str = "") -> Config:
        """Return a card with small buttons."""
        if self._family == MUSHROOM:
            card = {"type": "custom:mushroom-chips-card", "chips": parts}
            alignment = "justify" if alignment == "fill" else alignment
            return {**card, "alignment": alignment} if alignment else card
        if self._family == BUBBLE:
            group = {
                "buttons_layout": "inline",
                "justify_content": {"justify": "fill"}.get(alignment, alignment)
                or "start",
                "group": [{**part, "fill_width": False} for part in parts],
            }
            return {
                "type": BUBBLE_TYPE,
                "card_type": "sub-buttons",
                "hide_main_background": True,
                "sub_button": {"main": [], "bottom": [group]},
            }
        return {"type": "heading", "badges": parts}

    def _read_small(
        self, configs: Iterable[Any], rule: CardRule, node: Node
    ) -> list[Item]:
        """Read badges, chips, or small buttons."""
        items = []
        for config in configs:
            if isinstance(config, str):
                config = {"entity": config}
            if not isinstance(config, dict):
                continue
            item = READ[str(rule.family)](config)
            self._drop_usual_icon(item)
            self._remember(item, node)
            items.append(item)
        return items

    def _write_small(self, items: Iterable[Item]) -> tuple[list[Config], Written]:
        """Return the new small elements, and everything they cannot do."""
        written = [WRITE[self._family](item, self._snapshot) for item in items]
        return [part.config for part in written], _merged(written)

    def _ask_small(
        self, node: Node, cards: list[Config], notes: Written
    ) -> list[Config]:
        """Return new cards, or ask if one of their small elements loses something."""
        if not notes.lost:
            self._result.converted += 1
            self._note(notes, node)
            return cards
        if "template" in notes.lost:
            return self._template(node, cards[0])
        options = [
            Option("without", cards, lost=notes.lost),
            Option("original", [node.config]),
        ]
        lost = notes.lost[0]
        chosen = self._decisions.choose(
            f"partly_{slugify(lost)}",
            "partly",
            options,
            Place.of(node),
            recommended=1,
            missing=lost,
        )
        return self._use(chosen, node, notes)

    def _use(self, chosen: Option, node: Node, notes: Written) -> list[Config]:
        """Return the cards of an answer, and remember what they cannot do."""
        self._count(chosen, node)
        if chosen.key != "original":
            for key in notes.changed:
                self._add(self._result.changed, key, node)
            for key in chosen.lost:
                self._add(self._result.lost, key, node)
        return chosen.cards

    # Lists of entities

    def _list(self, node: Node, rule: CardRule) -> list[Config]:
        """Ask if a list becomes single cards."""
        if self._family == NATIVE:
            return self._keep(node, count=False)
        rows = [
            {"entity": row} if isinstance(row, str) else row
            for row in as_list(node.config.get("entities"))
        ]
        rows = [row for row in rows if row.get("type") not in _SPECIAL_ROWS]
        if not rows or any("type" in row or "entity" not in row for row in rows):
            return self._keep(node)
        glance = node.type == "glance"
        cards = []
        for row in rows:
            values: dict[str, Any] = {"entity": row["entity"]}
            for name, key in (
                ("name", "name"),
                ("icon", "icon"),
                ("tap", "tap_action"),
                ("hold", "hold_action"),
                ("double_tap", "double_tap_action"),
            ):
                if row.get(key):
                    values[name] = row[key]
            if row.get("show_state", node.config.get("show_state")) is False:
                values["hide_state"] = True
            if glance:
                values["vertical"] = True
            cards.append(self._write(Item("entity", values)).config)
        common = {
            key: value
            for key, value in node.config.items()
            if key in self._rules.common_keys and key != "type"
        }
        columns = node.config.get("columns") or min(len(cards), 4)
        box: Config = {"type": "vertical-stack", "cards": cards, **common}
        if glance:
            box = {"type": "grid", "columns": columns, "square": False} | box
            box["type"] = "grid"
        new = [box]
        if title := node.config.get("title"):
            new.insert(0, self._title(Item("heading", {"name": title})).config)
        chosen = self._decisions.choose(
            f"list_{node.type}",
            "list",
            [Option("original", [node.config]), Option("single", new)],
            Place.of(node),
            recommended=int(glance),
            card=node.type,
        )
        self._count(chosen, node)
        return chosen.cards

    # Rooms

    def _room_button(self, item: Item) -> Item:
        """Recognize a button which shows the values of a room."""
        content = [str(part) for part in as_list(item.values.get("content"))]
        sensors = [sensor_of(part) for part in content]
        areas = {
            entity.area if (entity := self._snapshot.entities.get(name or "")) else None
            for name in sensors
        }
        if not item.entity and not content:
            areas = self._areas_with_alerts(item)
        if item.entity or len(areas) != 1 or not (area := areas.pop()):
            return item
        values = {key: item.values[key] for key in item.values if key != "content"}
        values |= {"area": area, "text": SEPARATOR.join(content)}
        return replace(item, kind="area", values=values)

    def _areas_with_alerts(self, item: Item) -> set[str | None]:
        """Return the room of a button which only shows warnings, and has its name."""
        found = {
            entity.area
            for button in item.values.get("buttons", ())
            if _is_alert(button)
            and (entity := self._snapshot.entities.get(button["entity"]))
        }
        return {
            area_id
            for area_id in found
            if (area := self._snapshot.areas.get(area_id or ""))
            and area.name == item.values.get("name")
        }

    def _area(self, node: Node, item: Item) -> list[Config]:
        """Ask how to show a room."""
        item.dropped = [key for key in item.dropped if key not in _ROOM_KEYS]
        classes = self._room_classes(item, node.config)
        alerts, others = self._room_alerts(item, node.config)
        if self._family == NATIVE:
            values = {key: item.values[key] for key in item.values if key != "text"}
            simple = Item("area", values, item.features, item.common)
            native = self._rules.families[NATIVE].cards["area"]
            new = write(simple, native, {}).config
            if classes is None:
                return self._template(node, new)
            if classes:
                new["sensor_classes"] = classes
            if alerts:
                names = [str(sensor.device_class) for sensor in alerts]
                new["alert_classes"] = list(dict.fromkeys(names))
            if others:
                self._add(self._result.lost, "buttons", node)
            self._remember(item, node)
            self._result.converted += 1
            return [new]
        area = self._snapshot.areas.get(str(item.values.get("area")))
        title = item.values.get("name") or (area.name if area else "") or "Area"
        icon = area.icon if area and area.icon else "mdi:texture-box"
        path = self._path_of(item)
        view = self._view_for(path)
        key = slugify(str(title))
        excluded = as_list(node.config.get("exclude_entities"))
        shown, _ = room_values(
            self._snapshot, str(item.values.get("area")), classes or [], excluded
        )
        where = self._decisions.current("alerts", Letter.A)
        inside = alerts if where == Letter.A else []
        card = self._room_card(item, title, icon, path, shown=shown, alerts=inside)
        lost = self._room_losses(node.config, classes or [])
        if others:
            lost.append("buttons")
        if classes is None:
            lost.append("template")
        options = [Option("card", [card], lost=lost)]
        content = self._room_content(item, view, alerts)
        if self._family == BUBBLE:
            anchor = f"#{key}"
            options.append(
                Option(
                    "popup",
                    [
                        self._room_card(
                            item, title, icon, anchor, shown=shown, alerts=inside
                        ),
                        {
                            "type": BUBBLE_TYPE,
                            "card_type": "pop-up",
                            "hash": anchor,
                            "name": title,
                            "icon": icon,
                            "cards": content,
                        },
                    ],
                    lost=lost,
                )
            )
        else:
            options.append(Option("original", [node.config]))
        if view is None and content:
            room = {
                "title": title,
                "path": f"room-{key}",
                "icon": icon,
                "subview": True,
                "type": "sections",
                "sections": [{"type": "grid", "cards": content}],
            }
            link = f"/{self._paths[1]}/room-{key}"
            options.append(
                Option(
                    "subview",
                    [
                        self._room_card(
                            item, title, icon, link, shown=shown, alerts=inside
                        )
                    ],
                    [room],
                    lost=lost,
                )
            )
        chosen = self._decisions.choose(
            "area",
            "area",
            options,
            Place.of(node),
            recommended=int(self._family == BUBBLE),
            card=self._rules.families[self._family].name,
        )
        self._new_views.extend(chosen.views)
        if chosen.key != "original":
            self._remember(item, node)
            if alerts:
                example = self._room_card(
                    item, title, icon, path, shown=shown, alerts=alerts
                )
                self._ask_alerts(node, alerts, example)
        return self._use(chosen, node, Written({}))

    def _room_alerts(
        self, item: Item, config: Config
    ) -> tuple[list[Entity], list[Config]]:
        """Return the sensors with warnings of a room, and all other small buttons."""
        area = str(item.values.get("area"))
        others = []
        if "alert_classes" in config:
            classes = [str(name) for name in as_list(config["alert_classes"])]
            excluded = as_list(config.get("exclude_entities"))
            return room_alerts(self._snapshot, area, classes, excluded), others
        names = alerts_of(config.get("badge_icon"))
        if names:
            looks = ("badge_icon", "badge_color")
            item.dropped = [key for key in item.dropped if key not in looks]
        for button in item.values.get("buttons", ()):
            if _is_alert(button):
                names.append(button["entity"])
            else:
                others.append(button)
        found = [self._snapshot.entities.get(name) for name in names]
        return [entity for entity in found if entity and entity.device_class], others

    def _ask_alerts(self, node: Node, alerts: list[Entity], example: Config) -> None:
        """Ask where the warnings of all rooms belong."""
        chosen = self._decisions.choose(
            "alerts",
            "alerts",
            # The other examples need all rooms, so they follow at the end.
            [Option("in_card", [example]), Option("summary", []), Option("page", [])],
            Place.of(node),
            card=self._rules.families[self._family].name,
        )
        found = self._alerts.setdefault(node.view, {})
        found |= {sensor.entity_id: sensor for sensor in alerts}
        self._alerts_shown = chosen.key

    def _show_alerts(self, views: list[Config]) -> None:
        """Add the warnings of all rooms, if they are not a part of their cards."""
        if (decision := self._decisions.items.get("alerts")) is None:
            return
        everything = {
            name: sensor
            for found in self._alerts.values()
            for name, sensor in found.items()
        }
        page = self._alerts_page(list(everything.values()), views)
        _, summary, own_view = decision.options
        first = next(iter(self._alerts.values()))
        summary.cards = [self._alerts_heading(), *self._alert_cards(first.values())]
        own_view.cards = [
            card for section in page["sections"] for card in section["cards"]
        ]
        if self._alerts_shown == "page":
            self._new_views.append(page)
        if self._alerts_shown != "summary":
            return
        for index, found in self._alerts.items():
            view = views[index]
            conditions = [_while_on(name) for name in found]
            visibility = [{"condition": "or", "conditions": conditions}]
            heading = {**self._alerts_heading(), "visibility": visibility}
            cards = [heading, *self._alert_cards(found.values(), hide=True)]
            if "sections" in view:
                section = {"type": "grid", "cards": cards, "visibility": visibility}
                view["sections"] = [section, *view["sections"]]
            else:
                stack = {"type": "vertical-stack", "cards": cards}
                stack["visibility"] = visibility
                view["cards"] = [stack, *view.get("cards", ())]

    def _alerts_heading(self) -> Config:
        """Return the heading for the warnings."""
        return self._title(Item("heading", {"name": self._alerts_title})).config

    def _alert_cards(
        self, sensors: Iterable[Entity], *, hide: bool = False, rooms: bool = True
    ) -> list[Config]:
        """Return a card for each sensor, on request only while it has a warning."""
        result = []
        for sensor in sensors:
            values = {"entity": sensor.entity_id}
            area = self._snapshot.areas.get(sensor.area or "")
            if rooms and area and area.name.lower() not in sensor.name.lower():
                values["name"] = f"{area.name}: {sensor.name}"
            item = Item("entity", values)
            if hide:
                item.common["visibility"] = [_while_on(sensor.entity_id)]
            result.append(self._write(item).config)
        return result

    def _alerts_page(self, sensors: list[Entity], views: list[Config]) -> Config:
        """Return a view with the state of all sensors, sorted by their rooms."""
        rooms: dict[str, list[Entity]] = {}
        for sensor in sensors:
            rooms.setdefault(sensor.area or "", []).append(sensor)
        sections = []
        for area_id, found in rooms.items():
            area = self._snapshot.areas.get(area_id)
            name = area.name if area else self._alerts_title
            heading = self._title(Item("heading", {"name": name})).config
            cards = [heading, *self._alert_cards(found, rooms=False)]
            sections.append({"type": "grid", "cards": cards})
        used = {view.get("path") for view in (*views, *self._new_views)}
        path = next(
            name for name in ("alerts", "room-alerts", "all-alerts") if name not in used
        )
        return {
            "title": self._alerts_title,
            "path": path,
            "icon": "mdi:bell-outline",
            "type": "sections",
            "sections": sections,
        }

    def _room_classes(self, item: Item, config: Config) -> list[str] | None:
        """Return which values a room shows, or None if only a template knows."""
        if "sensor_classes" in config:
            return [str(name) for name in as_list(config["sensor_classes"])]
        text = item.values.get("text")
        result = []
        for part in str(text).split(SEPARATOR) if text else ():
            attributes = self._snapshot.attributes(sensor_of(part) or "")
            if not (name := attributes.get("device_class")):
                return None
            result.append(str(name))
        return result

    def _room_losses(self, config: Config, classes: list[str]) -> list[str]:
        """Return what only the native card of a room shows."""
        area_id = str(config.get("area"))
        area = self._snapshot.areas.get(area_id)
        lost = []
        _, complete = room_values(
            self._snapshot, area_id, classes, as_list(config.get("exclude_entities"))
        )
        if not complete:
            lost.append("values")
        display = config.get("display_type") or "picture"
        if (
            display == "camera"
            or config.get("show_camera")
            or (display == "picture" and area and area.picture)
        ):
            lost.append("picture")
        return lost

    def _path_of(self, item: Item) -> str:
        """Return where a card leads to."""
        tap = item.values.get("tap")
        if isinstance(tap, dict) and tap.get("action") == "navigate":
            return str(tap.get("navigation_path", ""))
        return str(item.values.get("path", ""))

    def _view_for(self, path: str) -> Config | None:
        """Return the view of this dashboard to which a link leads."""
        name = path.rstrip("/").rpartition("/")[2]
        if not name or path.startswith("#"):
            return None
        source = self._paths[0]
        if path.startswith("/") and not path.startswith(f"/{source}/"):
            return None
        for index, view in enumerate(self._views):
            if name in (view.get("path"), str(index)):
                return view
        return None

    def _room_card(
        self,
        item: Item,
        title: str,
        icon: str,
        path: str,
        *,
        shown: list[str],
        alerts: list[Entity],
    ) -> Config:
        """Return a card for a room which leads somewhere, and shows some values."""
        tap = {"action": "navigate", "navigation_path": path} if path else None
        area = str(item.values.get("area", ""))
        if self._family == BUBBLE:
            card: Config = {
                "type": BUBBLE_TYPE,
                "card_type": "button",
                "button_type": "name",
                "name": title,
                "icon": icon,
            }
            if tap:
                card["button_action"] = {"tap_action": tap}
        else:
            card = {
                "type": "custom:mushroom-template-card",
                "area": area,
                "primary": title,
                "icon": icon,
            }
            if color := item.values.get("color"):
                card["color"] = color
            if tap:
                card["tap_action"] = tap
            if item.features:
                card["features"] = item.features
        if shown and self._family == MUSHROOM:
            card["secondary"] = SEPARATOR.join(shown)
        elif shown:
            card["state_content"] = shown
        if alerts and self._family == MUSHROOM:
            # The same color as on the native card
            card |= {"badge_icon": alert_template(alerts), "badge_color": "orange"}
        elif alerts:
            buttons = [_alert_button(sensor) for sensor in alerts]
            card["sub_button"] = {"main": buttons}
        return {**card, **item.common}

    def _room_content(
        self, item: Item, view: Config | None, alerts: list[Entity]
    ) -> list[Config]:
        """Return the cards of a room: from its view, or for its entities."""
        if view is not None:
            node = Node((), {}, 0, view_title(view, 0))
            cards = [
                *(view.get("cards") or ()),
                *(
                    card
                    for section in view.get("sections") or ()
                    if isinstance(section, dict)
                    for card in section.get("cards") or ()
                ),
            ]
            # The room itself is already counted where it is.
            counted, shown = self._result, deepcopy(self._alerts)
            self._result = Result()
            result = self._cards(cards, node)
            self._result, self._alerts = counted, shown
            return result
        found = self._snapshot.in_area(str(item.values.get("area")))
        return [
            self._write(
                Item(
                    "entity",
                    {"entity": entity.entity_id},
                    [{"type": feature} for feature in _room_features(entity)],
                )
            ).config
            for entity in sorted(found, key=_room_order)
            if _room_order(entity)[0] < len(_ROOM_DOMAINS)
            or entity.device_class in _ROOM_SENSORS
            or entity in alerts
        ]

    def _popup(self, node: Node, rule: CardRule) -> list[Config]:
        """Turn a pop-up into a view of its own."""
        config = node.config
        title = str(config.get("name") or config.get("hash", "").strip("#"))
        anchor = str(config.get("hash", ""))
        path = slugify(anchor.strip("#")) or slugify(title)
        view: Config = {
            "title": title,
            "path": path,
            "subview": True,
            "type": "sections",
            "sections": [
                {"type": "grid", "cards": self._cards(config.get("cards"), node)}
            ],
        }
        if icon := config.get("icon"):
            view["icon"] = icon
        self._new_views.append(view)
        self._links[anchor] = f"/{self._paths[1]}/{path}"
        self._result.converted += 1
        return []

    # Notes

    def _remember(self, item: Item, node: Node) -> None:
        """Note keys of the source which nobody else knows."""
        for key in item.dropped:
            self._add(self._result.changed, key, node)
        for key in item.unknown:
            self._add(self._result.unknown, key, node)

    def _note(self, written: Written, node: Node, *, lost: bool = True) -> None:
        """Note what a new card cannot do."""
        for key in written.changed:
            self._add(self._result.changed, key, node)
        for key in written.lost if lost else ():
            self._add(self._result.lost, key, node)

    def _add(self, notes: dict[str, list[Place]], key: str, node: Node) -> None:
        """Add a place to a note."""
        notes.setdefault(key, []).append(Place.of(node))


def _stacked(cards: list[Config]) -> list[Config]:
    """Keep several cards together. A pop-up takes no space."""
    popups = [card for card in cards if card.get("card_type") == "pop-up"]
    others = [card for card in cards if card not in popups]
    if len(others) > 1:
        others = [{"type": "vertical-stack", "cards": others}]
    return [*others, *popups]


def _while_on(entity_id: str) -> Config:
    """Return the condition for a warning."""
    return {"condition": "state", "entity": entity_id, "state": "on"}


def _alert_button(sensor: Entity) -> Config:
    """Return a small button which is only visible while there is a warning."""
    return {
        "entity": sensor.entity_id,
        "icon": alert_icon(sensor),
        "visibility": [_while_on(sensor.entity_id)],
    }


def _is_alert(button: Config) -> bool:
    """Return True for a small button from above."""
    entity = str(button.get("entity"))
    return entity.startswith("binary_sensor.") and button.get("visibility") == [
        _while_on(entity)
    ]


def _is_calculated(config: Config, item: Item) -> bool:
    """Return True if a card contains a template nobody else can evaluate."""
    if not is_template(item.values.get("name")):
        # It only consists of names, and all families know them.
        config = {key: value for key, value in config.items() if key != "name"}
    return is_template(config)


def _merged(parts: Iterable[Written]) -> Written:
    """Return the notes of several elements together."""
    result = Written({})
    for part in parts:
        result.lost.extend(item for item in part.lost if item not in result.lost)
        result.changed.extend(
            item for item in part.changed if item not in result.changed
        )
    return result


def _part(config: Any, key: str) -> Any:
    """Return a value of something that should be a dictionary."""
    return config.get(key) if isinstance(config, dict) else None


def _continues(cards: list[Config], new: Any) -> bool:
    """Return True for badges directly below a heading."""
    return bool(
        cards
        and isinstance(new, dict)
        and new.get("type") == "heading"
        and "heading" not in new
        and isinstance(cards[-1], dict)
        and cards[-1].get("type") == "heading"
        and "badges" not in cards[-1]
    )


def _includes(config: Config) -> Iterable[Config]:
    """Return the filters which add entities."""
    content = config.get("filter")
    include = content.get("include") if isinstance(content, dict) else None
    return [item for item in as_list(include) if isinstance(item, dict)]


def _room_features(entity: Entity) -> tuple[str, ...]:
    """Return useful controls for an entity."""
    return _ROOM_DOMAINS.get(entity.domain, ())


def _room_order(entity: Entity) -> tuple[int, str]:
    """Sort the entities of a room by their kind and name."""
    domains = list(_ROOM_DOMAINS)
    index = domains.index(entity.domain) if entity.domain in domains else len(domains)
    return index, entity.name


def _finish_bubble(written: Written, item: Item) -> None:
    """Choose the behavior of a button, and show the state like a tile does."""
    config = written.config
    if config.get("card_type") == "button":
        if "button_type" not in config:
            toggles = item.domain in _TOGGLES
            hidden = item.values.get("hide_state")
            config["button_type"] = (
                "switch" if toggles else "name" if hidden else "state"
            )
        if config["button_type"] in ("switch", "slider") and not item.values.get(
            "hide_state"
        ):
            config.setdefault("state_content", ["state"])
