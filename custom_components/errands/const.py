"""Constants for the Errands integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "errands"

LABEL_NAME: Final = "Errand"
LABEL_ICON: Final = "mdi:clipboard-check-outline"
LABEL_DESCRIPTION: Final = (
    "Automations that run once and then switch themselves off (Errands integration)."
)

STORAGE_KEY: Final = DOMAIN
STORAGE_VERSION: Final = 1

# The automation integration fires this event when an automation's actions start,
# i.e. after its conditions passed. Kept as a string on purpose: the automation
# component is restructured between HA releases.
EVENT_AUTOMATION_TRIGGERED: Final = "automation_triggered"

AUTOMATION_DOMAIN: Final = "automation"
AUTOMATION_CONFIG_PATH: Final = "automations.yaml"

SIGNAL_DUE_ADDED: Final = f"{DOMAIN}_due_added"
SIGNAL_DUE_UPDATED: Final = f"{DOMAIN}_due_updated_{{}}"

SERVICE_CREATE: Final = "create"
SERVICE_REARM: Final = "rearm"
SERVICE_CANCEL: Final = "cancel"
SERVICE_LIST: Final = "list"

ATTR_NAME: Final = "name"
ATTR_AT: Final = "at"
ATTR_TRIGGERS: Final = "triggers"
ATTR_CONDITIONS: Final = "conditions"
ATTR_ACTIONS: Final = "actions"
ATTR_DESCRIPTION: Final = "description"
ATTR_DELETE: Final = "delete"
ATTR_STATUS: Final = "status"

STATUS_PENDING: Final = "pending"
STATUS_OVERDUE: Final = "overdue"
STATUS_DONE: Final = "done"
STATUS_PAUSED: Final = "paused"
STATUSES: Final = (STATUS_PENDING, STATUS_OVERDUE, STATUS_DONE, STATUS_PAUSED)

CARD_FILENAME: Final = "errands-card.js"
CARD_URL_BASE: Final = "/errands_static"
