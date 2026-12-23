"""Constants for the Dashboard Tools integration."""

from enum import StrEnum
import logging
from typing import Final

DOMAIN: Final = "dashboard_tools"
LOGGER: Final = logging.getLogger(__package__)

SUBENTRY_PROJECT: Final = "project"

ACTION_ACCEPT: Final = "accept_finding"
ATTR_ACCEPTED: Final = "accepted"
ATTR_FINDING: Final = "finding"
ATTR_PROJECT: Final = "project"

CONF_ADDRESS = "address"
CONF_CODE = "code"
CONF_GOAL: Final = "goal"
CONF_SOURCE: Final = "source"
CONF_TARGET: Final = "target"
CONF_ACCEPTED: Final = "accepted"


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


class Letter(StrEnum):
    """Options of a decision, and the states of its entity."""

    A = "a"
    B = "b"
    C = "c"
