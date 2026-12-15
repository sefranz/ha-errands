"""Errand bookkeeping: label, self-disable, due times and automation writes."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import copy
from dataclasses import dataclass
from datetime import datetime
import logging
import os
from typing import Any
import uuid

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    EVENT_STATE_CHANGED,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import (
    entity_registry as er,
    label_registry as lr,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util, slugify
from homeassistant.util.file import write_utf8_file_atomic
from homeassistant.util.yaml import dump, load_yaml

from .const import (
    AUTOMATION_CONFIG_PATH,
    AUTOMATION_DOMAIN,
    DOMAIN,
    EVENT_AUTOMATION_TRIGGERED,
    LABEL_DESCRIPTION,
    LABEL_ICON,
    LABEL_NAME,
    SIGNAL_DUE_ADDED,
    SIGNAL_DUE_UPDATED,
    STATUS_DONE,
    STATUS_OVERDUE,
    STATUS_PAUSED,
    STATUS_PENDING,
    STORAGE_KEY,
    STORAGE_VERSION,
)

_LOGGER = logging.getLogger(__name__)

_STATUS_ORDER = {STATUS_OVERDUE: 0, STATUS_PENDING: 1, STATUS_PAUSED: 2, STATUS_DONE: 3}


@dataclass
class ErrandRecord:
    """What the integration stores about one errand (keyed by automation id)."""

    name: str
    due: datetime | None = None
    armed_at: datetime | None = None

    def as_dict(self) -> dict[str, Any]:
        """Serialise for storage."""
        return {
            "name": self.name,
            "due": self.due.isoformat() if self.due else None,
            "armed_at": self.armed_at.isoformat() if self.armed_at else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ErrandRecord:
        """Deserialise from storage."""
        return cls(
            name=data.get("name") or "",
            due=dt_util.parse_datetime(data["due"]) if data.get("due") else None,
            armed_at=(
                dt_util.parse_datetime(data["armed_at"])
                if data.get("armed_at")
                else None
            ),
        )


def derive_status(
    enabled: bool,
    last_triggered: datetime | None,
    armed_at: datetime | None,
    due: datetime | None,
    now: datetime,
) -> str:
    """Derive an errand's status from its automation.

    Enabled is pending (overdue when a due time has passed). Disabled is done
    when it ran since it was last armed, else paused.
    """
    if enabled:
        if due is not None and due <= now:
            return STATUS_OVERDUE
        return STATUS_PENDING
    if last_triggered is not None and (armed_at is None or last_triggered >= armed_at):
        return STATUS_DONE
    return STATUS_PAUSED


def normalize_at(value: datetime) -> datetime:
    """Treat a naive datetime as local time and return it in UTC."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt_util.get_default_time_zone())
    return dt_util.as_utc(value)


def summarize_triggers(triggers: Any) -> str | None:
    """Return a short, human readable summary of an automation's triggers."""
    if not isinstance(triggers, list):
        triggers = [triggers] if isinstance(triggers, dict) else []
    parts: list[str] = []
    for trig in triggers:
        if not isinstance(trig, dict):
            continue
        kind = trig.get("trigger") or trig.get("platform") or "trigger"
        detail = None
        for key in ("entity_id", "zone", "event_type", "at", "event", "topic"):
            if value := trig.get(key):
                detail = ", ".join(value) if isinstance(value, list) else str(value)
                break
        if kind == "zone" and trig.get("event"):
            detail = f"{trig.get('entity_id')} {trig['event']} {trig.get('zone')}"
        elif kind == "state" and "to" in trig:
            detail = f"{detail} → {trig['to']}"
        parts.append(f"{kind}: {detail}" if detail else str(kind))
    return "; ".join(parts) or None


class ErrandsManager:
    """Owns the errand label, storage, listeners and the automation writes."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialise."""
        self.hass = hass
        self.entry = entry
        self.records: dict[str, ErrandRecord] = {}
        self.label_id: str | None = None
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, STORAGE_KEY
        )
        self._write_lock = asyncio.Lock()
        self._unsubs: list[Callable[[], None]] = []

    # ------------------------------------------------------------------ setup

    async def async_setup(self) -> None:
        """Load storage, ensure the label and start listening."""
        data = await self._store.async_load() or {}
        self.records = {
            automation_id: ErrandRecord.from_dict(rec)
            for automation_id, rec in data.get("errands", {}).items()
        }
        self.label_id = self._ensure_label(data.get("label_id"))
        self._prune()

        self._unsubs.append(
            self.hass.bus.async_listen(
                EVENT_AUTOMATION_TRIGGERED, self._handle_automation_triggered
            )
        )
        self._unsubs.append(
            self.hass.bus.async_listen(
                EVENT_STATE_CHANGED,
                self._handle_state_changed,
                event_filter=_is_automation_switched_on,
            )
        )
        self._unsubs.append(
            self.hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED,
                self._handle_registry_updated,
                event_filter=_is_automation_removed,
            )
        )
        self._save()

    async def async_unload(self) -> None:
        """Stop listening and write pending changes."""
        while self._unsubs:
            self._unsubs.pop()()
        await self._store.async_save(self._data_to_save())

    def _ensure_label(self, stored_id: str | None) -> str:
        """Return the errand label's id, creating the label when missing."""
        labels = lr.async_get(self.hass)
        if stored_id and labels.async_get_label(stored_id):
            return stored_id
        if label := labels.async_get_label_by_name(LABEL_NAME):
            return label.label_id
        return labels.async_create(
            LABEL_NAME, icon=LABEL_ICON, description=LABEL_DESCRIPTION
        ).label_id

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(self._data_to_save, 1)

    def _data_to_save(self) -> dict[str, Any]:
        return {
            "label_id": self.label_id,
            "errands": {k: v.as_dict() for k, v in self.records.items()},
        }

    # -------------------------------------------------------------- lookups

    def is_errand(self, entity_id: str) -> bool:
        """Return True when the automation entity carries the errand label."""
        entry = er.async_get(self.hass).async_get(entity_id)
        return bool(
            entry is not None
            and entry.domain == AUTOMATION_DOMAIN
            and self.label_id in entry.labels
        )

    def automation_id_for(self, entity_id: str) -> str:
        """Return the automation id (its unique id) of an errand entity."""
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is None or entry.domain != AUTOMATION_DOMAIN:
            raise ServiceValidationError(
                f"{entity_id} is not an automation",
                translation_domain=DOMAIN,
                translation_key="not_an_automation",
                translation_placeholders={"entity_id": entity_id},
            )
        if self.label_id not in entry.labels:
            raise ServiceValidationError(
                f"{entity_id} is not an errand",
                translation_domain=DOMAIN,
                translation_key="not_an_errand",
                translation_placeholders={"entity_id": entity_id},
            )
        return entry.unique_id

    def automation_entity_id(self, automation_id: str) -> str | None:
        """Return the automation entity id for an automation id."""
        return er.async_get(self.hass).async_get_entity_id(
            AUTOMATION_DOMAIN, AUTOMATION_DOMAIN, automation_id
        )

    def due_entity_id(self, automation_id: str) -> str | None:
        """Return the due-time sensor's entity id, if the errand has one."""
        return er.async_get(self.hass).async_get_entity_id(
            "sensor", DOMAIN, due_unique_id(automation_id)
        )

    # ------------------------------------------------------------ listeners

    @callback
    def _handle_automation_triggered(self, event: Event) -> None:
        """Switch an errand off as soon as its actions start."""
        entity_id = event.data.get(ATTR_ENTITY_ID)
        if not entity_id or not self.is_errand(entity_id):
            return
        _LOGGER.debug("Errand %s ran, switching it off", entity_id)
        self.hass.async_create_task(
            self.hass.services.async_call(
                AUTOMATION_DOMAIN,
                "turn_off",
                {ATTR_ENTITY_ID: entity_id, "stop_actions": False},
                blocking=True,
                context=event.context,
            ),
            f"errands turn off {entity_id}",
        )

    @callback
    def _handle_state_changed(self, event: Event) -> None:
        """Remember when an errand was switched on (armed), however it happened."""
        entity_id = event.data["entity_id"]
        if not self.is_errand(entity_id):
            return
        entry = er.async_get(self.hass).async_get(entity_id)
        assert entry is not None
        record = self.records.get(entry.unique_id)
        if record is None:
            record = self.records[entry.unique_id] = ErrandRecord(
                name=event.data["new_state"].name
            )
        record.armed_at = dt_util.utcnow()
        self._save()

    @callback
    def _handle_registry_updated(self, event: Event) -> None:
        """Forget errands whose automation was deleted."""
        self._prune()

    @callback
    def _prune(self) -> None:
        """Drop records (and due sensors) of automations that no longer exist."""
        ent_reg = er.async_get(self.hass)
        for automation_id in list(self.records):
            if self.automation_entity_id(automation_id) is None:
                self._forget(automation_id, ent_reg)

    @callback
    def _forget(self, automation_id: str, ent_reg: er.EntityRegistry) -> None:
        self.records.pop(automation_id, None)
        if due_entity := self.due_entity_id(automation_id):
            ent_reg.async_remove(due_entity)
        self._save()

    # -------------------------------------------------------------- actions

    async def async_create(
        self,
        name: str,
        actions: list[dict[str, Any]],
        *,
        at: datetime | None = None,
        triggers: list[dict[str, Any]] | None = None,
        conditions: list[dict[str, Any]] | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        """Create an errand: a labelled single-run automation in automations.yaml."""
        if (at is None) == (triggers is None):
            raise ServiceValidationError(
                "Give either at or triggers",
                translation_domain=DOMAIN,
                translation_key="at_or_triggers",
            )
        automation_id = uuid.uuid4().hex
        due_entity_id: str | None = None
        due: datetime | None = None

        if at is not None:
            due = normalize_at(at)
            self._ensure_future(due)
            due_entity_id = er.async_get(self.hass).async_get_or_create(
                "sensor",
                DOMAIN,
                due_unique_id(automation_id),
                suggested_object_id=f"errand_{slugify(name) or 'unnamed'}_due",
                config_entry=self.entry,
            ).entity_id
            triggers = [{"trigger": "time", "at": due_entity_id}]

        config: dict[str, Any] = {
            "id": automation_id,
            "alias": name,
            "description": description or "Errand (runs once, then switches off).",
            "mode": "single",
            "triggers": triggers,
            "conditions": conditions or [],
            "actions": actions,
        }

        try:
            await self._async_validate(automation_id, config)
        except ServiceValidationError:
            if due_entity_id:
                er.async_get(self.hass).async_remove(due_entity_id)
            raise

        now = dt_util.utcnow()
        self.records[automation_id] = ErrandRecord(name=name, due=due, armed_at=now)
        self._save()
        if due is not None:
            async_dispatcher_send(self.hass, SIGNAL_DUE_ADDED, automation_id)

        await self._async_write_automation(automation_id, config)
        await self.hass.services.async_call(
            AUTOMATION_DOMAIN, "reload", {"id": automation_id}, blocking=True
        )

        ent_reg = er.async_get(self.hass)
        entity_id = self.automation_entity_id(automation_id)
        if entity_id is None:
            raise HomeAssistantError(
                "The errand was written to automations.yaml but Home Assistant did"
                " not load it. Is automations.yaml included in configuration.yaml?"
            )
        entry = ent_reg.async_get(entity_id)
        assert entry is not None and self.label_id is not None
        ent_reg.async_update_entity(entity_id, labels={*entry.labels, self.label_id})

        return {
            "entity_id": entity_id,
            "automation_id": automation_id,
            "due_entity_id": due_entity_id,
            "due": due.isoformat() if due else None,
        }

    async def async_rearm(self, entity_id: str, at: datetime | None = None) -> None:
        """Arm an errand again, optionally with a new due time."""
        automation_id = self.automation_id_for(entity_id)
        record = self.records.setdefault(
            automation_id, ErrandRecord(name=self._name_of(entity_id))
        )
        if at is not None:
            if self.due_entity_id(automation_id) is None:
                raise ServiceValidationError(
                    f"{entity_id} has no due time to move",
                    translation_domain=DOMAIN,
                    translation_key="not_a_time_errand",
                    translation_placeholders={"entity_id": entity_id},
                )
            due = normalize_at(at)
            self._ensure_future(due)
            record.due = due
            async_dispatcher_send(
                self.hass, SIGNAL_DUE_UPDATED.format(automation_id)
            )
        record.armed_at = dt_util.utcnow()
        self._save()
        await self.hass.services.async_call(
            AUTOMATION_DOMAIN, "turn_on", {ATTR_ENTITY_ID: entity_id}, blocking=True
        )

    async def async_cancel(self, entity_id: str, delete: bool = False) -> None:
        """Switch an errand off, or delete its automation and due sensor."""
        automation_id = self.automation_id_for(entity_id)
        if not delete:
            await self.hass.services.async_call(
                AUTOMATION_DOMAIN,
                "turn_off",
                {ATTR_ENTITY_ID: entity_id},
                blocking=True,
            )
            return

        await self._async_delete_automation(automation_id)
        ent_reg = er.async_get(self.hass)
        # Like HA's automation editor: removing the registry entry removes the entity.
        ent_reg.async_remove(entity_id)
        self._forget(automation_id, ent_reg)

    @callback
    def async_list(self, status: str | None = None) -> list[dict[str, Any]]:
        """Return all errands with their derived status."""
        ent_reg = er.async_get(self.hass)
        now = dt_util.utcnow()
        errands: list[dict[str, Any]] = []
        if self.label_id is None:
            return errands
        for entry in er.async_entries_for_label(ent_reg, self.label_id):
            if entry.domain != AUTOMATION_DOMAIN:
                continue
            state = self.hass.states.get(entry.entity_id)
            record = self.records.get(entry.unique_id)
            last_triggered = _last_triggered(state)
            due = record.due if record else None
            item_status = derive_status(
                enabled=state is not None and state.state == STATE_ON,
                last_triggered=last_triggered,
                armed_at=record.armed_at if record else None,
                due=due,
                now=now,
            )
            if status and item_status != status:
                continue
            errands.append(
                {
                    "entity_id": entry.entity_id,
                    "automation_id": entry.unique_id,
                    "name": (state.name if state else None)
                    or (record.name if record else None)
                    or entry.entity_id,
                    "status": item_status,
                    "due": due.isoformat() if due else None,
                    "due_entity_id": self.due_entity_id(entry.unique_id),
                    "armed_at": record.armed_at.isoformat()
                    if record and record.armed_at
                    else None,
                    "last_triggered": last_triggered.isoformat()
                    if last_triggered
                    else None,
                    "trigger_summary": self._trigger_summary(entry.entity_id),
                }
            )
        far = "9999"
        errands.sort(
            key=lambda e: (
                _STATUS_ORDER[e["status"]],
                e["due"] or far
                if e["status"] in (STATUS_OVERDUE, STATUS_PENDING)
                else "",
                # Newest first for done/paused: invert by sorting on a negated key.
                -_ts(e["last_triggered"]),
                e["name"].lower(),
            )
        )
        return errands

    # -------------------------------------------------------------- helpers

    def _name_of(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        return state.name if state else entity_id

    def _trigger_summary(self, entity_id: str) -> str | None:
        """Summarise the automation's triggers from its loaded config, if available."""
        component = self.hass.data.get(AUTOMATION_DOMAIN)
        get_entity = getattr(component, "get_entity", None)
        if get_entity is None:
            return None
        entity = get_entity(entity_id)
        raw = getattr(entity, "raw_config", None)
        if not isinstance(raw, dict):
            return None
        return summarize_triggers(raw.get("triggers", raw.get("trigger")))

    @staticmethod
    def _ensure_future(due: datetime) -> None:
        if due <= dt_util.utcnow():
            raise ServiceValidationError(
                "The due time must be in the future",
                translation_domain=DOMAIN,
                translation_key="due_in_past",
            )

    async def _async_validate(self, automation_id: str, config: dict[str, Any]) -> None:
        """Validate an automation config the way HA's automation editor does."""
        # Imported here: this is HA-internal code (see README, "Compatibility").
        from homeassistant.components.automation.config import (  # noqa: PLC0415
            async_validate_config_item,
        )

        try:
            await async_validate_config_item(
                self.hass, automation_id, copy.deepcopy(config)
            )
        except Exception as err:  # probatio.Invalid or HomeAssistantError
            raise ServiceValidationError(
                f"Invalid errand: {err}",
                translation_domain=DOMAIN,
                translation_key="invalid_errand",
                translation_placeholders={"error": str(err)},
            ) from err

    async def _async_write_automation(
        self, automation_id: str, config: dict[str, Any]
    ) -> None:
        path = self.hass.config.path(AUTOMATION_CONFIG_PATH)

        def write() -> None:
            current = _read_automations(path)
            current = [a for a in current if a.get("id") != automation_id]
            current.append(config)
            write_utf8_file_atomic(path, dump(current))

        async with self._write_lock:
            await self.hass.async_add_executor_job(write)

    async def _async_delete_automation(self, automation_id: str) -> None:
        path = self.hass.config.path(AUTOMATION_CONFIG_PATH)

        def delete() -> bool:
            current = _read_automations(path)
            kept = [a for a in current if a.get("id") != automation_id]
            if len(kept) == len(current):
                return False
            write_utf8_file_atomic(path, dump(kept))
            return True

        async with self._write_lock:
            if not await self.hass.async_add_executor_job(delete):
                raise ServiceValidationError(
                    "This errand is not in automations.yaml, so it cannot be"
                    " deleted here. Delete it in the automation editor.",
                    translation_domain=DOMAIN,
                    translation_key="not_in_automations_yaml",
                )


def due_unique_id(automation_id: str) -> str:
    """Unique id of an errand's due-time sensor."""
    return f"{automation_id}_due"


def _read_automations(path: str) -> list[dict[str, Any]]:
    if not os.path.isfile(path):
        return []
    data = load_yaml(path)
    return list(data) if isinstance(data, list) else []


def _last_triggered(state: State | None) -> datetime | None:
    if state is None:
        return None
    value = state.attributes.get("last_triggered")
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return dt_util.parse_datetime(value)
    return None


def _ts(value: str | None) -> float:
    if not value:
        return 0.0
    parsed = dt_util.parse_datetime(value)
    return parsed.timestamp() if parsed else 0.0


@callback
def _is_automation_switched_on(event_data: dict[str, Any]) -> bool:
    if not event_data["entity_id"].startswith(f"{AUTOMATION_DOMAIN}."):
        return False
    old: State | None = event_data.get("old_state")
    new: State | None = event_data.get("new_state")
    return (
        old is not None
        and new is not None
        and old.state == STATE_OFF
        and new.state == STATE_ON
    )


@callback
def _is_automation_removed(event_data: dict[str, Any]) -> bool:
    return event_data.get("action") == "remove" and str(
        event_data.get("entity_id", "")
    ).startswith(f"{AUTOMATION_DOMAIN}.")
