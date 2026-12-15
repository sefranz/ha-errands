"""Unit tests for derived status and trigger summaries, plus the config flow."""

from __future__ import annotations

from datetime import timedelta

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util

from custom_components.errands.const import DOMAIN
from custom_components.errands.manager import derive_status, summarize_triggers

NOW = dt_util.utcnow()
EARLIER = NOW - timedelta(hours=1)
LATER = NOW + timedelta(hours=1)


def test_status_pending() -> None:
    assert derive_status(True, None, EARLIER, LATER, NOW) == "pending"
    assert derive_status(True, None, None, None, NOW) == "pending"


def test_status_overdue() -> None:
    assert derive_status(True, None, EARLIER, EARLIER, NOW) == "overdue"


def test_status_done() -> None:
    assert derive_status(False, NOW, EARLIER, EARLIER, NOW) == "done"
    assert derive_status(False, NOW, None, None, NOW) == "done"


def test_status_paused() -> None:
    assert derive_status(False, None, EARLIER, None, NOW) == "paused"
    # Ran before it was last armed, then switched off by hand.
    assert derive_status(False, EARLIER, NOW, None, NOW) == "paused"


def test_trigger_summary() -> None:
    assert summarize_triggers([{"trigger": "time", "at": "sensor.x"}]) == "time: sensor.x"
    assert (
        summarize_triggers(
            [{"trigger": "zone", "entity_id": "person.a", "zone": "zone.home", "event": "leave"}]
        )
        == "zone: person.a leave zone.home"
    )
    assert summarize_triggers([{"platform": "sun", "event": "sunset"}]) == "sun: sunset"
    assert summarize_triggers([]) is None


async def test_config_flow_single_instance(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"
