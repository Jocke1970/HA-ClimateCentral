# ClimateCentral 2026.12.0b14-dev6

Development-only: opt-in native **shadow** telemetry. Legacy YAML, scheduler, history and original economics remain authoritative; no climate commands or legacy file writes. Do not install over a working system until the migration/cutover has been tested. Nothing in dev6 automatically enables native recording.

## Native setup

A developer with an existing unified preview entry can call the admin-only action `climatecentral.configure_native`. It validates and stores a separate complete settings object using HA Store. To import settings, first stage a migration as in dev5, then pass the returned verified generation ID (64 hex characters). All files in the staged generation are reverified, including the allowlisted helper snapshot; the valid single-hose field calibration is copied as an estimated setting. The generation is not changed. The import is deliberately limited to the selected Lyfco installation. Missing flows remain unknown. Native settings are frozen until explicitly changed; no dependence on live YAML helpers or telemetry sensors.

Example **manual** configuration (sensor IDs must match the installation; no example airflow values are supplied):
```yaml
action: climatecentral.configure_native
data:
  confirm: true
  enabled: true
  settings:
    sources:
      power: sensor.lyfco_12k_duo_power
      inlet: sensor.lyfco_12k_insugsluft
      outlet: sensor.lyfco_12k_utblas
      room: sensor.tvoc_temperatur
    model: measured
    hose: single_hose
    heat_threshold: 300
    cool_threshold: 300
```

Add optional source roles `outdoor`, `rh_inlet`, `rh_outlet`, `rh_room`, `rh_outdoor`, and measured `heat_supply`, `heat_exhaust`, `cool_supply`, `cool_exhaust` objects (low/high in m³/h). An unspecified/missing flow is not assumed to be calibrated. Assumed/reference models remain explicitly selectable. A field profile imported from staging retains its estimated status; this is a frozen calibration, not an automatically updated dated profile. Do not supply manual settings and generation together. Set `enabled: false` with confirmation and omit both settings/generation to pause recording while retaining settings and files. Re-enabling creates a new session. A corrupt settings store is not silently replaced.

## Recording and data boundaries

Native records are separate schema-1 JSONL files in `/config/.storage/climatecentral_native/<entry-id>/`, partitioned by local month and recording session. At most one sample per 45 seconds; coordinator refresh normally every minute, after HA startup. Writes are flushed and fsynced. A write/replay error stops recording, never overwrites existing logs, and appears in the native sensor. Reconfiguration explicitly begins a new session. Old records are not deleted; monitor local disk usage. No record is manufactured for the elapsed time since the previous installation. Legacy and shadow recordings can overlap and must never be added together.

The target climate and fault entity, mapped temperature/RH probes and independent power meter are read directly. W/kW and °C/°F are normalized; inlet/outlet/power are limited to 180 seconds freshness and room/outdoor/RH to 900 seconds. Unknown or invalid measurements remain null. Native instantaneous performance is gated by reachability/fault, operating mode, measured power and calibration. Explicit HVAC defrost action is excluded; the legacy inferred defrost detector is not ported yet. Consequently native heating estimates are provisional.

Daily, weekly and monthly observed coverage, estimated above-threshold runtime, meter-derived electricity and matched heat/COP and cooling/EER are recalculated from raw samples with their recorded settings (not the cached result). Minimum scope is adjacent same-session samples, consecutive sequence, at most 90 seconds apart. No cross-restart interpolation, no bridging connectivity/airflow/mode changes for thermal results. Intervals crossing local midnight are split. Meter integration continues independently while the climate connection is down; it is an estimate, not the existing cumulative kWh sensor. Gross/net thermal/electricity coverage is separate; total cooling includes humidity when eligible. Period cache refreshes every five minutes and at day rollover. Periods cover only native records; they do not merge legacy heating/gas/electricity economics or archive data.

The separate `sensor.climatecentral_native_telemetry` publishes native read-only sample, settings, log status and period reports. Its actual ID can be assigned by HA. The card shows a separate shadow section only when the matching sensor has been enabled/data are present. Override `native_entity` if HA assigns a different entity ID. All existing controls and legacy readouts are untouched.

## Before beta

- Test real HA and compare native vs legacy on the same measurement period, without combining them.
- Port native inferred defrost/cycles/filter maintenance, historical heating economics and tariff/gas settings.
- Verify migrated history and exclusive writer ownership/cutover/rollback; keep legacy logs unchanged.
- Complete scheduler ownership and native timer/calendar actions, resource registration and HACS packaging.
