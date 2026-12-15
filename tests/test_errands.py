"""End-to-end tests for errands: create, self-disable, re-arm, cancel, list."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
import yaml

from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er, label_registry as lr
from homeassistant.util import dt as dt_util

from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.errands.const import DOMAIN, LABEL_NAME

pytestmark = pytest.mark.usefixtures("setup_errands")

RAN_EVENT = "errand_test_ran"
ACTIONS = [{"event": RAN_EVENT}]


async def _create(hass: HomeAssistant, **data) -> dict:
    return await hass.services.async_call(
        DOMAIN, "create", data, blocking=True, return_response=True
    )


async def _list(hass: HomeAssistant, **data) -> list[dict]:
    result = await hass.services.async_call(
        DOMAIN, "list", data, blocking=True, return_response=True
    )
    return result["errands"]


async def test_label_created(hass: HomeAssistant) -> None:
    """Setting up creates the Errand label."""
    assert lr.async_get(hass).async_get_label_by_name(LABEL_NAME) is not None


async def test_card_registered(hass: HomeAssistant, mock_frontend) -> None:
    """The card's JavaScript is served and added to the frontend."""
    mock_frontend.assert_called_once()
    url = mock_frontend.call_args.args[1]
    assert url.startswith("/errands_static/errands-card.js?v=")


async def test_naive_at_is_local_time(hass: HomeAssistant) -> None:
    """A due time without an offset is read in HA's time zone."""
    local = (dt_util.now() + timedelta(days=1)).replace(microsecond=0)
    result = await _create(
        hass,
        name="Naive",
        at=local.replace(tzinfo=None).isoformat(),
        actions=ACTIONS,
    )
    await hass.async_block_till_done()
    sensor = hass.states.get(result["due_entity_id"])
    assert dt_util.parse_datetime(sensor.state) == local


async def test_create_time_errand(
    hass: HomeAssistant, automations_yaml: Path
) -> None:
    """A time errand is a labelled single-mode automation pointing at its due sensor."""
    due = dt_util.now().replace(microsecond=0) + timedelta(days=1)
    result = await _create(hass, name="Light X", at=due.isoformat(), actions=ACTIONS)
    await hass.async_block_till_done()

    entity_id = result["entity_id"]
    assert result["due_entity_id"] == "sensor.errand_light_x_due"
    assert hass.states.get(entity_id).state == "on"

    sensor = hass.states.get("sensor.errand_light_x_due")
    assert sensor is not None
    assert dt_util.parse_datetime(sensor.state) == due

    written = yaml.safe_load(automations_yaml.read_text())
    assert len(written) == 1
    assert written[0]["alias"] == "Light X"
    assert written[0]["mode"] == "single"
    assert written[0]["triggers"] == [
        {"trigger": "time", "at": "sensor.errand_light_x_due"}
    ]

    label_id = lr.async_get(hass).async_get_label_by_name(LABEL_NAME).label_id
    assert label_id in er.async_get(hass).async_get(entity_id).labels

    [item] = await _list(hass)
    assert item["entity_id"] == entity_id
    assert item["status"] == "pending"
    assert item["trigger_summary"] == "time: sensor.errand_light_x_due"


async def test_time_errand_runs_once_and_switches_off(hass: HomeAssistant) -> None:
    """At the due time the errand runs, then is off and done."""
    ran = async_capture_events(hass, RAN_EVENT)
    due = dt_util.utcnow().replace(microsecond=0) + timedelta(minutes=5)
    result = await _create(hass, name="Soon", at=due.isoformat(), actions=ACTIONS)
    await hass.async_block_till_done()

    async_fire_time_changed(hass, due)
    await hass.async_block_till_done()

    assert len(ran) == 1
    assert hass.states.get(result["entity_id"]).state == "off"
    [item] = await _list(hass)
    assert item["status"] == "done"


async def test_event_errand_self_disables_and_rearms(hass: HomeAssistant) -> None:
    """An event errand switches off after one run and runs again after rearm."""
    ran = async_capture_events(hass, RAN_EVENT)
    result = await _create(
        hass,
        name="On ping",
        triggers=[{"trigger": "event", "event_type": "ping"}],
        actions=ACTIONS,
    )
    entity_id = result["entity_id"]
    assert result["due_entity_id"] is None

    hass.bus.async_fire("ping")
    await hass.async_block_till_done()
    hass.bus.async_fire("ping")
    await hass.async_block_till_done()

    assert len(ran) == 1
    assert hass.states.get(entity_id).state == "off"
    assert (await _list(hass))[0]["status"] == "done"

    await hass.services.async_call(
        DOMAIN, "rearm", {"entity_id": entity_id}, blocking=True
    )
    assert hass.states.get(entity_id).state == "on"
    assert (await _list(hass))[0]["status"] == "pending"

    hass.bus.async_fire("ping")
    await hass.async_block_till_done()
    assert len(ran) == 2
    assert hass.states.get(entity_id).state == "off"


async def test_failed_condition_keeps_errand_armed(hass: HomeAssistant) -> None:
    """automation_triggered fires only after conditions pass, so no self-disable."""
    hass.states.async_set("input_boolean.gate", "off")
    result = await _create(
        hass,
        name="Gated",
        triggers=[{"trigger": "event", "event_type": "ping"}],
        conditions=[
            {"condition": "state", "entity_id": "input_boolean.gate", "state": "on"}
        ],
        actions=ACTIONS,
    )
    hass.bus.async_fire("ping")
    await hass.async_block_till_done()
    assert hass.states.get(result["entity_id"]).state == "on"

    hass.states.async_set("input_boolean.gate", "on")
    hass.bus.async_fire("ping")
    await hass.async_block_till_done()
    assert hass.states.get(result["entity_id"]).state == "off"


async def test_rearm_with_new_due_time(hass: HomeAssistant) -> None:
    """Rearm with at moves the due sensor and runs at the new time."""
    ran = async_capture_events(hass, RAN_EVENT)
    first = dt_util.utcnow().replace(microsecond=0) + timedelta(minutes=5)
    result = await _create(hass, name="Twice", at=first.isoformat(), actions=ACTIONS)
    await hass.async_block_till_done()
    async_fire_time_changed(hass, first)
    await hass.async_block_till_done()
    assert len(ran) == 1

    second = first + timedelta(hours=1)
    await hass.services.async_call(
        DOMAIN,
        "rearm",
        {"entity_id": result["entity_id"], "at": second.isoformat()},
        blocking=True,
    )
    await hass.async_block_till_done()
    sensor = hass.states.get(result["due_entity_id"])
    assert dt_util.parse_datetime(sensor.state) == second
    assert hass.states.get(result["entity_id"]).state == "on"

    async_fire_time_changed(hass, second)
    await hass.async_block_till_done()
    assert len(ran) == 2
    assert hass.states.get(result["entity_id"]).state == "off"


async def test_rearm_at_on_event_errand_fails(hass: HomeAssistant) -> None:
    """Only time errands have a due time to move."""
    result = await _create(
        hass, name="Ev", triggers=[{"trigger": "event", "event_type": "x"}], actions=ACTIONS
    )
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "rearm",
            {
                "entity_id": result["entity_id"],
                "at": (dt_util.now() + timedelta(hours=1)).isoformat(),
            },
            blocking=True,
        )


async def test_cancel_pauses(hass: HomeAssistant) -> None:
    """Cancel without delete switches the errand off; it was not run, so paused."""
    result = await _create(
        hass, name="Ev", triggers=[{"trigger": "event", "event_type": "x"}], actions=ACTIONS
    )
    await hass.services.async_call(
        DOMAIN, "cancel", {"entity_id": result["entity_id"]}, blocking=True
    )
    assert hass.states.get(result["entity_id"]).state == "off"
    assert (await _list(hass, status="paused"))[0]["entity_id"] == result["entity_id"]
    assert await _list(hass, status="pending") == []


async def test_cancel_delete(hass: HomeAssistant, automations_yaml: Path) -> None:
    """Cancel with delete removes the automation, its sensor and the record."""
    due = dt_util.now() + timedelta(days=1)
    result = await _create(hass, name="Gone", at=due.isoformat(), actions=ACTIONS)
    await hass.async_block_till_done()
    await hass.services.async_call(
        DOMAIN,
        "cancel",
        {"entity_id": result["entity_id"], "delete": True},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert yaml.safe_load(automations_yaml.read_text()) == []
    assert hass.states.get(result["entity_id"]) is None
    assert hass.states.get(result["due_entity_id"]) is None
    ent_reg = er.async_get(hass)
    assert ent_reg.async_get(result["entity_id"]) is None
    assert ent_reg.async_get(result["due_entity_id"]) is None
    assert await _list(hass) == []


async def test_hand_labelled_automation_is_an_errand(
    hass: HomeAssistant, automations_yaml: Path
) -> None:
    """Any automation with the Errand label switches itself off after a run."""
    automations_yaml.write_text(
        yaml.safe_dump(
            [
                {
                    "id": "manual1",
                    "alias": "Manual",
                    "triggers": [{"trigger": "event", "event_type": "ping"}],
                    "actions": ACTIONS,
                }
            ]
        )
    )
    await hass.services.async_call("automation", "reload", blocking=True)
    entity_id = "automation.manual"
    label_id = lr.async_get(hass).async_get_label_by_name(LABEL_NAME).label_id
    er.async_get(hass).async_update_entity(entity_id, labels={label_id})

    hass.bus.async_fire("ping")
    await hass.async_block_till_done()

    assert hass.states.get(entity_id).state == "off"
    [item] = await _list(hass)
    assert item["status"] == "done"
    assert item["due"] is None


async def test_unlabelled_automation_untouched(
    hass: HomeAssistant, automations_yaml: Path
) -> None:
    """Automations without the label keep running."""
    automations_yaml.write_text(
        yaml.safe_dump(
            [
                {
                    "id": "plain",
                    "alias": "Plain",
                    "triggers": [{"trigger": "event", "event_type": "ping"}],
                    "actions": ACTIONS,
                }
            ]
        )
    )
    await hass.services.async_call("automation", "reload", blocking=True)
    hass.bus.async_fire("ping")
    await hass.async_block_till_done()
    assert hass.states.get("automation.plain").state == "on"


@pytest.mark.parametrize(
    "data",
    [
        {"name": "Both", "at": "2099-01-01 10:00", "triggers": [{"trigger": "event", "event_type": "x"}]},
        {"name": "Neither"},
        {"name": "Past", "at": "2000-01-01 10:00"},
        {"name": "Bad", "triggers": [{"trigger": "no_such_trigger"}]},
    ],
)
async def test_create_rejects(hass: HomeAssistant, automations_yaml: Path, data) -> None:
    """Invalid errands are refused and nothing is written."""
    with pytest.raises(Exception):  # noqa: B017 - schema or validation error
        await hass.services.async_call(
            DOMAIN, "create", {**data, "actions": ACTIONS}, blocking=True
        )
    assert yaml.safe_load(automations_yaml.read_text()) == []
    assert er.async_entries_for_config_entry(
        er.async_get(hass), hass.config_entries.async_entries(DOMAIN)[0].entry_id
    ) == []


async def test_due_survives_reload(
    hass: HomeAssistant, setup_errands: MockConfigEntry
) -> None:
    """The due sensor comes back from storage after the entry reloads."""
    due = dt_util.utcnow().replace(microsecond=0) + timedelta(days=2)
    result = await _create(hass, name="Keep", at=due.isoformat(), actions=ACTIONS)
    await hass.async_block_till_done()

    assert await hass.config_entries.async_reload(setup_errands.entry_id)
    await hass.async_block_till_done()

    sensor = hass.states.get(result["due_entity_id"])
    assert dt_util.parse_datetime(sensor.state) == due
    hass_events: list[Event] = async_capture_events(hass, RAN_EVENT)
    async_fire_time_changed(hass, due)
    await hass.async_block_till_done()
    assert len(hass_events) == 1
    assert hass.states.get(result["entity_id"]).state == "off"
