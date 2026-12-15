# Errands for Home Assistant

An **errand** is an ordinary Home Assistant automation that runs **once** and then
switches itself off. "Switch off the hallway light on Tuesday at 13:15", "next time I
leave for work, remind me about the parcel": create it, it fires once, it is done. Re-arm
it when you need it again.

Errands are plain automations in `automations.yaml` with the label **Errand**, so the
automation editor, traces and logbook all work on them unchanged. The integration adds:

- **Self-disable.** When an errand's actions start (after its conditions passed), the
  integration switches the automation off with `stop_actions: false`, so the run
  finishes. Any automation you label *Errand* by hand behaves the same way.
- **Due times.** A time errand gets a timestamp sensor, `sensor.errand_<name>_due`, and
  its time trigger points at that sensor. Moving the errand only changes the sensor.
- **Actions** `errands.create`, `errands.rearm`, `errands.cancel` and `errands.list`.
- **Dashboard cards** to list, re-arm, edit, cancel and create errands. They ship with
  the integration; there is no separate resource to add.

## Install

Requires Home Assistant 2026.10 or newer.

1. In HACS / Marketplace, add `https://github.com/sefranz/ha-errands` as a custom
   repository of type *Integration*, then install **Errands**.
2. Restart Home Assistant.
3. **Settings → Devices & services → Add integration → Errands.**
4. Add the cards to a dashboard (see [Cards](#cards)).

Your `configuration.yaml` must include `automations.yaml` (`automation: !include
automations.yaml`), as a default install does.

## Cards

| Card | What it shows |
| ---- | ------------- |
| `custom:errands-list-card` | The errands with their status and due time, and Re-arm, Edit, Cancel and Delete. |
| `custom:errands-create-card` | The form to create an errand: name, when (date and time, or any trigger), optional conditions, and actions. |
| `custom:errands-card` | Both in one card; the form opens from a "New errand" button. |

```yaml
type: custom:errands-list-card
title: Errands        # optional
show_done: true       # optional, hide done errands with false
```

```yaml
type: custom:errands-create-card
title: New errand     # optional
```

Creating, editing and deleting are for admin users; the list and Re-arm work for everyone.

## Status

The status is derived, there is no second source of truth:

| Status  | Automation | Ran since it was last armed |
| ------- | ---------- | --------------------------- |
| Pending | on         | no                          |
| Overdue | on         | no, and the due time passed |
| Done    | off        | yes                         |
| Paused  | off        | no                          |

Nothing happens to overdue errands: a time trigger never fires for a time that has
passed. Re-arm them with a new time, or cancel them.

## Actions

### `errands.create` (admin)

| Field        | Required | Description                                          |
| ------------ | -------- | ---------------------------------------------------- |
| `name`       | yes      | Name of the errand (the automation's alias).         |
| `at`         | one of   | Due date and time. Without an offset: HA's time zone.|
| `triggers`   | one of   | Any automation triggers.                             |
| `conditions` | no       | Conditions that must pass.                           |
| `actions`    | yes      | What the errand does.                                |
| `description`| no       | The automation's description.                        |

Returns `entity_id`, `automation_id`, `due_entity_id` and `due` when called with a response.

```yaml
action: errands.create
data:
  name: Switch off the hallway light
  at: "2026-12-16 13:15"
  actions:
    - action: light.turn_off
      target:
        entity_id: light.hallway
```

```yaml
action: errands.create
data:
  name: Parcel reminder
  triggers:
    - trigger: zone
      entity_id: person.sebastian_franz
      zone: zone.home
      event: leave
  actions:
    - action: notify.mobile_app_phone
      data:
        message: Take the parcel to the post office
```

### `errands.rearm`

`entity_id` (the errand's automation), optional `at` (new due time, time errands only).
Switches the errand on again.

### `errands.cancel` (admin)

`entity_id`, optional `delete`. Switches the errand off, or with `delete: true` removes the
automation from `automations.yaml` together with its due-time sensor.

### `errands.list`

Optional `status` (`pending`, `overdue`, `done`, `paused`). Returns
`{errands: [{entity_id, automation_id, name, status, due, due_entity_id, armed_at,
last_triggered, trigger_summary}]}`.

## Behaviour to know

- "Run actions" in the automation editor also counts as a run, so it switches the errand
  off too.
- Switching an errand on by hand (automation toggle) re-arms it, just like `errands.rearm`.
- Unloading the integration leaves the automations in place; they just no longer
  switch themselves off.
- Creating and deleting errands needs an admin user, like the automation editor. The list
  and re-arm work for everyone.

## Compatibility

Two parts use Home Assistant internals that are not public APIs:

- `errands.create` validates errands with HA's automation config validator and writes
  `automations.yaml` the way the automation editor does.
- The card's create form reuses HA's own trigger, condition and action editors. If they
  cannot be loaded, the form falls back to JSON text fields.

The tests run weekly in CI against the latest Home Assistant test release to catch
changes early.

## Development

```bash
python3.14 -m venv .venv && .venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
```

`scripts/develop` starts a throwaway Home Assistant with the integration at
http://localhost:8123 (`HA_VERSION=2026.12.2 scripts/develop` to pin a version).

## Releases

Versions follow `MAJOR.MINOR.PATCH`. Each `vX.Y.Z` tag publishes a GitHub release, which
the Marketplace offers as an update.

## License

MIT
