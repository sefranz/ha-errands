"""Due-time sensors: one timestamp sensor per time errand."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ErrandsConfigEntry
from .const import SIGNAL_DUE_ADDED, SIGNAL_DUE_UPDATED
from .manager import ErrandsManager, due_unique_id


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ErrandsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up due-time sensors for all time errands, now and later."""
    manager = entry.runtime_data

    async_add_entities(
        ErrandDueSensor(manager, automation_id)
        for automation_id, record in manager.records.items()
        if record.due is not None
    )

    @callback
    def add(automation_id: str) -> None:
        async_add_entities([ErrandDueSensor(manager, automation_id)])

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_DUE_ADDED, add))


class ErrandDueSensor(SensorEntity):
    """When a time errand is due. The errand's time trigger points at this sensor."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clipboard-clock-outline"
    _attr_should_poll = False

    def __init__(self, manager: ErrandsManager, automation_id: str) -> None:
        """Initialise."""
        self._manager = manager
        self._automation_id = automation_id
        self._attr_unique_id = due_unique_id(automation_id)
        record = manager.records.get(automation_id)
        self._attr_name = f"{record.name if record else 'Errand'} due"
        self._attr_extra_state_attributes = {"automation_id": automation_id}

    @property
    def native_value(self) -> datetime | None:
        """Return the due time."""
        record = self._manager.records.get(self._automation_id)
        return record.due if record else None

    async def async_added_to_hass(self) -> None:
        """Follow due-time changes."""
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DUE_UPDATED.format(self._automation_id),
                self.async_write_ha_state,
            )
        )
