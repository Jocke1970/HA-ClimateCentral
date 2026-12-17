# ClimateCentral 2026.12.0b14-dev5

Development build, not a release or an instruction to replace a working installation. Dev5 remains read-only toward climate devices. No changes were made to the running HA system.

## Connectivity and independent activity

The selected climate entity is the source of HA reachability: recognized HVAC modes (including off) are connected, unavailable is disconnected, unknown/missing is unknown. This does **not** identify the underlying Wi-Fi/Tuya/network cause. The new connectivity binary sensor has the connectivity device class; default Lyfco ID is `binary_sensor.climatecentral_lyfco_connectivity` (HA may assign another ID). It listens for state transitions, checkpoints every five minutes and at transitions/clean shutdown, and tracks connected, disconnected and unknown seconds by local day and month. Availability is connected seconds divided by observed known seconds, not wall-clock availability. Days are retained for 400 days, recent outage records for 100 events. An observed outage starting from a connected state counts as confirmed. Initial offline, unknown→offline, and restart gaps are partial episodes, separately counted; absent HA time and gaps over 180 s are not interpolated. No auto-power-cycle or device command is issued.

The separate operation preview uses an external meter when recent (180 s), in W or kW, and a configurable threshold (300 W default). High power indicates estimated activity only, not a verified compressor state or HVAC mode. The optional existing cumulative daily/monthly electricity sensors are read independently; the new integration does not reset or integrate a second energy counter. Legacy defaults apply only after selecting the Lyfco installation. Fault code null with communication loss is not a verified machine fault. Live COP/EER is blocked until connected and an eligible fresh sample arrives; reconnection does not restart the machine. The card displays an amber nonanimated Wi-Fi-off header, external room temperature and power, labels stale meter samples as last values, disables climate commands, and shows communication statistics in the energy/diagnostics expander. Its existing resource is not replaced automatically.

## Explicit migration staging

With the existing installation backed up, a developer testing the installed preview may invoke the admin-only HA action:

```yaml
action: climatecentral.stage_migration
data:
  confirm: true
```

This creates an isolated, content-addressed generation beneath `/config/.storage/climatecentral_migration/<entry-id>/`. The source files are not changed: scheduler deadlines and consumed occurrence records, milestone storage, field profile, matching legacy telemetry CSV, performance JSONL, derived daily/field/replay archives. A limited allowlist of present HA helper values and legacy calculation payloads is captured separately; missing values are not manufactured. Each copied file is hashed and checked; invalid scheduler/profile/milestone stores or changed source files abort staging. An identical verified generation is reused; modified or corrupt existing snapshots are not overwritten. New generations are separate copies rather than destructive upgrades; repeated snapshots with changed data consume local disk space. The migration preview exposes the generation and verification result. A restart discovers manifest metadata only, not a fresh verification of all archived bytes.

This is a **staged migration** only. The live preview still reads legacy sources and YAML helpers. A final cutover must be made with legacy writers quiescent, a newly verified snapshot and explicit ownership activation; never replay overdue timers or unconfirmed commands from a snapshot. Dev5 cannot arm a second scheduler, and it does not delete old YAML, modify registry IDs or use the copied records to control the appliance. Disabling/removing the preview config entry stops event listeners; original legacy data and the live UI remain unchanged. The static path is per-process; automatic dashboard resource registration is pending. Stage generations remain on disk for recovery.

## Cooling period calculation

Read the monthly schema-3 JSONL samples and run the existing performance engine with the **recorded** configuration. Gross/net sensible and gross/net total EER have independent matched seconds, kWh cooling, kWh electricity and ratios (W/W). Only adjacent valid active cool samples with unchanged fan/airflow/hose/threshold and at most 90 seconds between observations are matched; duplicates/conflicts and unavailable data are skipped. The ratios are sums of energy divided by matched electricity, not averages of instantaneous EER. Cooling reports are separate from original heating calendar values. No replacement cost comparison for cooling. Current-month figures appear in diagnostics if the unified preview is configured; the pure calculator also supports a week. UI navigation for earlier cooling periods and persisted native telemetry producers are pending.

## Before beta

- Validate on a real HA Core/Lyfco instance (the tests use pure engines and mocked HA).
- Implement native telemetry, calibration/settings and derived counters without legacy YAML; use the validated staged data rather than copying on each upgrade.
- Implement exclusive scheduler ownership, explicit activation/recovery/rollback with legacy YAML removed from active processing, and native timer/calendar actions. Keep original history intact and avoid stale command replay.
- Integration-managed resource registration and Marketplace packaging; confirm no duplicate elements or resource registrations.

Do not install dev5 over a working b13/dev3 setup. Develop and verify on dev; no beta or main promotion yet.
