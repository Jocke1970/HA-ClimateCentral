# ClimateCentral b14-dev4 — unified migration preview

Development branch only. This is a safe observation step, **not an installer, replacement for legacy packages or Marketplace release**. It does not activate a new scheduler, issue climate commands, alter Lovelace resources, seed milestones, append logs, rewrite archives or copy/delete any original storage.

## What is new

`custom_components/climatecentral/` contains the three existing calculation engines, a single configuration entry, a coordinator and separate diagnostic sensors. The JS card is bundled unchanged and served via `/climatecentral/frontend/climatecentral-card.js?v=2026.12.0b14.dev4`. That URL is available for future resource registration; do not register it along with the already installed card (same custom element). The legacy card and services remain the active UI.

The config flow is available in Swedish and English. Choose the climate entity and its fault binary sensor. Legacy Lyfco history, helper IDs, telemetry and performance are **opt-in** and bound to `climate.lyfco_12k_duo` to avoid false historical attribution to another device. Optional selectors override the existing telemetry and defrost sensor IDs; no new helpers are created. A different climate device can inspect its scheduler storage only. Only one preview entry is currently supported.

Preview sensors (default IDs; HA can assign different IDs if there is a conflict):

| Entity | Purpose |
| --- | --- |
| `sensor.climatecentral_migration_preview` | Version, legacy runtime evidence, original-store validation status, source file counts, timer/rule/milestone counts, bundled card URL. |
| `sensor.climatecentral_scheduler_preview` | Read-only snapshot of absolute timer deadline, remaining time, rules, next future occurrence, consumed markers and recent execution history. `ready: false` always. |
| `sensor.climatecentral_calendar_preview` | Current local calendar month, original and recalculated Field results, visible legacy milestones. Does not write derived files. |
| `sensor.climatecentral_performance_preview` | Current-mode COP/EER preview using the existing source sample and helper calibration, with freshness/fault/defrost checks; supplemental logging disabled. |

The preview polls at 60 seconds; historical month aggregation refreshes every five minutes and at month changes. Missing/invalid sources have explicit states and are not replaced with defaults. The scheduler records are not consumed even if a deadline has already passed or the prior execution was reserved. The file-count inventory is not proof of data completeness. Runtime evidence is diagnostic, not yet an ownership lock.

## Verification and rollback

Do not change working HA installation until a prototype has passed CI and been explicitly selected for field testing. At that stage take a full backup including `.storage`, YAML packages and raw telemetry first. Add **ClimateCentral** as a second, read-only integration (do not remove old ones). Select explicit legacy history only for the existing Lyfco. Verify the four preview sensors against the existing dashboard and original scheduler storage. Confirm old controls, timers, schedules, history and logging remain functional. Disable/remove the preview config entry to stop its coordinator. Static URL registration lasts until restart, but the setup does not add a dashboard resource. Existing storage and YAML need no rollback because they were never changed by this integration.

## Pending before beta

- Runtime ownership and safe cutover with a restart-safe migration copy and a clearly armed scheduler; tests for activation, missed events, and rollback.
- Native producers to replace YAML-dependent telemetry, calibration helpers and cumulative period counters with durable storage, preserving entity history.
- Native calendar selection and milestone editing, configurable sensor mapping for other devices, integration-managed frontend resource registration without duplicates.
- Full Home Assistant Core integration tests in addition to the pure/mocked regression suite, and real Lyfco verification.
- Marketplace packaging/validation and release metadata after those steps.

The legacy controllers and sources remain in the repo as the reference; the copied pure engines/card have a parity test so unintentional drift is caught while migrating.
