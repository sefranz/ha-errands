"""Errands: automations that run once and then switch themselves off."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .const import CARD_FILENAME, CARD_URL_BASE, DOMAIN
from .manager import ErrandsManager
from .services import async_setup_services

PLATFORMS: list[Platform] = [Platform.SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type ErrandsConfigEntry = ConfigEntry[ErrandsManager]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions and serve the dashboard card."""
    async_setup_services(hass)

    integration = await async_get_integration(hass, DOMAIN)
    card = Path(__file__).parent / "frontend" / CARD_FILENAME
    url = f"{CARD_URL_BASE}/{CARD_FILENAME}"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(url, str(card), cache_headers=False)]
    )
    # The version query makes browsers fetch the card again after an update.
    add_extra_js_url(hass, f"{url}?v={integration.version}")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ErrandsConfigEntry) -> bool:
    """Set up errands from the config entry."""
    manager = ErrandsManager(hass, entry)
    await manager.async_setup()
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ErrandsConfigEntry) -> bool:
    """Unload. Errand automations stay; they just stop switching themselves off."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_unload()
    return unloaded
