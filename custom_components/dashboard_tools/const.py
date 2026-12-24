"""Constants for the Dashboard Tools integration."""

from enum import StrEnum
import logging
from typing import Final

DOMAIN: Final = "dashboard_tools"
LOGGER: Final = logging.getLogger(__package__)

SUBENTRY_PROJECT: Final = "project"

ACTION_ACCEPT: Final = "accept_finding"
ACTION_APPLY: Final = "apply_finding"
ACTION_UNDO: Final = "undo"
ATTR_ACCEPTED: Final = "accepted"
ATTR_DAYS: Final = "days"
ATTR_FINDING: Final = "finding"
ATTR_NOTE: Final = "note"
ATTR_PROJECT: Final = "project"

# How long a finding is hidden if the user does not want to decide now
SNOOZE_DAYS: Final = 30

CONF_ADDRESS = "address"
CONF_CODE = "code"
CONF_GOAL: Final = "goal"
CONF_SOURCE: Final = "source"
CONF_TARGET: Final = "target"
CONF_ACTION: Final = "action"
CONF_ACCEPTED: Final = "accepted"
CONF_FINDING: Final = "finding"
CONF_STATE: Final = "state"


class Goal(StrEnum):
    """What a project does."""

    # Find problems, and apply the suggestions in a copy.
    CHECK = "check"
    # Rebuild a dashboard with the cards of one family.
    NATIVE = "native"
    MUSHROOM = "mushroom"
    BUBBLE = "bubble"


class Group(StrEnum):
    """Kind of a finding, starting with the most important one."""

    ERROR = "error"
    FUTURE = "future"
    LOAD = "load"
    SIMPLIFY = "simplify"


class Certainty(StrEnum):
    """How sure a finding is."""

    CERTAIN = "certain"
    LIKELY = "likely"
    POSSIBLE = "possible"


class Effort(StrEnum):
    """How much work a suggestion is."""

    # The new dashboard already contains it.
    NONE = "none"
    LOW = "low"
    HIGH = "high"


class Status(StrEnum):
    """What the user thinks about a finding."""

    OPEN = "open"
    ACCEPTED = "accepted"
    SNOOZED = "snoozed"


class Step(StrEnum):
    """What the user does with a suggestion in the dialog."""

    NEXT = "next"
    BACK = "back"
    APPLY = "apply"
    ACCEPT = "accept"


class Letter(StrEnum):
    """Options of a decision, and the states of its entity."""

    A = "a"
    B = "b"
    C = "c"
