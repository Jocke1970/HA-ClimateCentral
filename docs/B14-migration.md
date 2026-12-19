# b14 — migration beta checklist

This prerelease is for an existing installation with a verified HA backup and
configuration backup. It is not a destructive migration. Keep all existing
YAML packages, legacy integrations, telemetry and dashboards until verified.

## 1. Install in parallel

- In HACS add https://github.com/Jocke1970/HA-ClimateCentral as an Integration
  custom repository if not already present. Enable prereleases and select
  **2026.12.0b14**. Do not install the dev branch or older package zip.
- Restart Home Assistant. Add ClimateCentral under Devices & services if not
  present; choose the existing climate device, fault sensor, optional power and
  energy sensors. Enable legacy history only for the existing Lyfco installation.
- Confirm the migration preview reports version 2026.12.0b14 and correct target.
  It registers the bundled Lovelace card in storage mode (manual review needed
  for duplicate resources/YAML mode). Keep a record of the previous card URL.
- Check integration logs, availability and operation preview. Verify actual
  existing climate controls before making any change to timer/scheduler ownership.

## 2. Verify pricing and native data

- Configure integration options to select EnergyInsights current and monthly
  gross price; make any reserve source explicit. Check economics preview
  against measured meter power × current gross price / 1000.
- Create a verified snapshot using `climatecentral.stage_migration`
  with `confirm: true`. If files change during staging, retry during a quiet
  period. Never remove originals. Record the generation hash.
- With correct calibration/source settings, explicitly enable native shadow
  recording via `climatecentral.configure_native` (see [DEV6](DEV6-native-telemetry.md)).
  Compare against the existing sensors; verify COP/EER, diagnostics, mode,
  power, temperatures, and price provenance. Confirm the new numeric COP/EER
  sensors actually work before replacing graph references or removing
  temporary template sensors.
- The linked economics options require a verified generation hash and explicit
  offset-aware ISO cutover selected after checking native coverage. Legacy
  recorded prices and native gross prices are kept separate. The link is a
  read-only projection of staged CSV before and native observations after the
  cutover. It does not import arbitrary past prices or replace all legacy
  calendar functions. Uncertain quarter boundaries remain unpriced.

## 3. Ownership and rollback

- Do not activate native scheduling until the preflight and legacy-writer
  disablement are verified; follow [DEV11](DEV11-scheduler.md). No duplicate
  scheduler owners. No automatic legacy writer removal.
- Only disable an individual old feature after verifying its new replacement
  and confirming historical continuity. Some legacy calendar/milestone
  functions remain available through the existing packages.
- If necessary, undo the individual cutover, pause native recording, deactivate
  the native scheduler, and restore the old configuration/resource from the
  backups. Preserve raw native telemetry and staged snapshots, even if the
  integration is unloaded. Do not delete the HA recorder database.

Checklist: installation/version, source mappings, prices, COP/EER, logging and
restart, legacy history and linked reports, timer/scheduler ownership, dashboard
resource, and offline/reconnect behavior. Real HA verification remains required
before promoting to main.

## Maintainer release activation

The CI workflow publishes a prerelease only after successful regression tests
on a push to *beta* whose head commit subject is exactly
`Publish approved beta <manifest-version>` (substitute the actual version).
This is an explicit release action after maintainer approval, not a general
release-on-merge rule. Routine dev, PR and beta builds do not publish; existing
tags are never overwritten, main is not changed, and release permissions are
scoped to the conditional publication job. The prerelease tag must match the
verified beta commit and manifest.
