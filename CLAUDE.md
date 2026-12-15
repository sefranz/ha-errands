# CLAUDE.md

Home Assistant custom integration `errands` (HACS/Marketplace repo): automations with the
label "Errand" that switch themselves off after one run, plus the `custom:errands-card`
dashboard card. README.md describes the behaviour; this file is for working on the code.

## Commands

```bash
.venv/bin/pytest                 # tests (pytest-homeassistant-custom-component, Python 3.14)
scripts/develop                  # throwaway HA at http://localhost:8123 using ./config
node --check custom_components/errands/frontend/errands-card.js
```

## Layout

- `manager.py`: `ErrandsManager`, all logic. Owns the label, the `Store` (due time and
  armed_at per automation id), the listeners (`automation_triggered` → `automation.turn_off`
  with `stop_actions: false`; off→on state change → armed_at; registry removal → prune), and
  create/rearm/cancel/list. `derive_status()` is the status table from the README.
- `services.py`: schemas (probatio, not voluptuous) and registration. create/cancel are admin.
- `sensor.py`: one timestamp sensor per time errand; the errand's time trigger points at it.
  Its registry entry is created before the automation is written, so the entity id is known.
- `frontend/errands-card.js`: vanilla custom elements (no Lit import): `ErrandsCard`
  (`errands-card`, list + form behind a button) and two subclasses that only flip static
  flags, `errands-list-card` (`createMode = null`) and `errands-create-card`
  (`showList = false`, `createMode = "inline"`). Served at
  `/errands_static/errands-card.js` and added with `frontend.add_extra_js_url`. Bump
  `CARD_VERSION` together with `manifest.json`'s version.

## Releasing

Bump `version` in `manifest.json` and `CARD_VERSION` in the card to the same value,
commit, then `git tag vX.Y.Z && git push origin main vX.Y.Z`. The Release workflow checks
the versions match and publishes a GitHub release; the Marketplace offers it as an update.

## HA internals in use (check on HA upgrades)

- `homeassistant.components.automation.config.async_validate_config_item`
- `automations.yaml` written with `util.yaml.dump` + `util.file.write_utf8_file_atomic`,
  then `automation.reload` with `{"id": ...}`; deleting removes the automation's registry entry.
- Automation entity `raw_config` (for the trigger summary only; failure → no summary).
- Card: `partial-panel-resolver._getRoutes(...)` and `ha-panel-config.routerOptions` to load
  `ha-automation-trigger/condition/action`; JSON fallback if they don't load.

Tests mock the frontend (`hass_frontend` is not installed) via `mock_frontend` in conftest.
