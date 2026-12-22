"""Fixtures for the Dashboard Tools tests."""

from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.typing import MockHAClientWebSocket, WebSocketGenerator

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from .common import HOME, SOURCE, TARGET, create_dashboard, create_home


@pytest.fixture
async def client(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    hass_ws_client: WebSocketGenerator,
    tmp_path: Path,
) -> MockHAClientWebSocket:
    """Return a connection to a home with a dashboard, and with an empty one."""
    await hass.config.async_update(language="en")
    # Files of cards belong to the test.
    config = hass.config.path

    def path(*parts: str) -> str:
        if parts and parts[0] == "www":
            return str(tmp_path.joinpath(*parts))
        return config(*parts)

    hass.config.path = path  # type: ignore[method-assign]
    assert await async_setup_component(hass, "lovelace", {})
    create_home(hass)
    result = await hass_ws_client(hass)
    await create_dashboard(result, SOURCE, "Example home", HOME)
    await create_dashboard(result, TARGET, "New home")
    return result


@pytest.fixture(autouse=True)
def short_measurement() -> Generator[None]:
    """Do not wait for changes of states."""
    with patch("custom_components.dashboard_tools.config_flow.MEASURE_SECONDS", 0.01):
        yield
