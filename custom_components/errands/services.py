"""Errands actions: create, rearm, cancel and list."""

from __future__ import annotations

from typing import Any

import probatio as pb

from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service

from .const import (
    ATTR_ACTIONS,
    ATTR_AT,
    ATTR_CONDITIONS,
    ATTR_DELETE,
    ATTR_DESCRIPTION,
    ATTR_NAME,
    ATTR_STATUS,
    ATTR_TRIGGERS,
    DOMAIN,
    SERVICE_CANCEL,
    SERVICE_CREATE,
    SERVICE_LIST,
    SERVICE_REARM,
    STATUSES,
)
from .manager import ErrandsManager

_LIST_OF_DICTS = pb.All(cv.ensure_list, [dict])

CREATE_SCHEMA = pb.Schema(
    {
        pb.Required(ATTR_NAME): cv.string,
        pb.Exclusive(ATTR_AT, "when"): cv.datetime,
        pb.Exclusive(ATTR_TRIGGERS, "when"): _LIST_OF_DICTS,
        pb.Optional(ATTR_CONDITIONS): _LIST_OF_DICTS,
        pb.Required(ATTR_ACTIONS): _LIST_OF_DICTS,
        pb.Optional(ATTR_DESCRIPTION): cv.string,
    }
)
REARM_SCHEMA = pb.Schema(
    {
        pb.Required(ATTR_ENTITY_ID): cv.entity_id,
        pb.Optional(ATTR_AT): cv.datetime,
    }
)
CANCEL_SCHEMA = pb.Schema(
    {
        pb.Required(ATTR_ENTITY_ID): cv.entity_id,
        pb.Optional(ATTR_DELETE, default=False): cv.boolean,
    }
)
LIST_SCHEMA = pb.Schema({pb.Optional(ATTR_STATUS): pb.In(STATUSES)})


def _manager(hass: HomeAssistant) -> ErrandsManager:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError(
            "The Errands integration is not set up",
            translation_domain=DOMAIN,
            translation_key="not_loaded",
        )
    return entries[0].runtime_data


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the errands actions (once per HA run)."""

    async def create(call: ServiceCall) -> ServiceResponse:
        result: dict[str, Any] = await _manager(hass).async_create(
            call.data[ATTR_NAME],
            call.data[ATTR_ACTIONS],
            at=call.data.get(ATTR_AT),
            triggers=call.data.get(ATTR_TRIGGERS),
            conditions=call.data.get(ATTR_CONDITIONS),
            description=call.data.get(ATTR_DESCRIPTION),
        )
        return result if call.return_response else None

    async def rearm(call: ServiceCall) -> None:
        await _manager(hass).async_rearm(
            call.data[ATTR_ENTITY_ID], at=call.data.get(ATTR_AT)
        )

    async def cancel(call: ServiceCall) -> None:
        await _manager(hass).async_cancel(
            call.data[ATTR_ENTITY_ID], delete=call.data[ATTR_DELETE]
        )

    async def list_errands(call: ServiceCall) -> ServiceResponse:
        return {"errands": _manager(hass).async_list(call.data.get(ATTR_STATUS))}

    # Create and cancel write automations.yaml, like the automation editor: admins only.
    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_CREATE,
        create,
        CREATE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    async_register_admin_service(hass, DOMAIN, SERVICE_CANCEL, cancel, CANCEL_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_REARM, rearm, REARM_SCHEMA)
    hass.services.async_register(
        DOMAIN,
        SERVICE_LIST,
        list_errands,
        LIST_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
