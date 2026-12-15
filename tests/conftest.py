"""Fixtures for Errands tests."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from homeassistant import config as conf_util
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.errands.const import DOMAIN


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom_components/ in every test."""
    return


@pytest.fixture(autouse=True)
def mock_frontend(hass: HomeAssistant) -> Generator[MagicMock]:
    """Skip the real frontend (it needs the hass_frontend package)."""
    hass.config.components.add("frontend")
    with patch("custom_components.errands.add_extra_js_url") as add_url:
        yield add_url


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir: str) -> str:
    """Use a temporary config dir, so tests can write automations.yaml."""
    return hass_tmp_config_dir


@pytest.fixture
def automations_yaml(hass_config_dir: str) -> Path:
    """A configuration.yaml that includes automations.yaml, like a default install."""
    config_dir = Path(hass_config_dir)
    (config_dir / "configuration.yaml").write_text(
        "automation: !include automations.yaml\n"
    )
    path = config_dir / "automations.yaml"
    path.write_text("[]\n")
    return path


@pytest.fixture
async def setup_errands(hass: HomeAssistant, automations_yaml: Path) -> MockConfigEntry:
    """Set up automation from configuration.yaml, then the Errands entry."""
    await async_setup_component(hass, "homeassistant", {})
    config = await conf_util.async_hass_config_yaml(hass)
    assert await async_setup_component(hass, "automation", config)
    entry = MockConfigEntry(domain=DOMAIN, title="Errands", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
