# ClimateCentral Marketplace migration

Target: 2026.12.0b14 prerelease after CI and migration validation. This is a development plan, not an installer.

## Safety contract

- One integration domain: climatecentral. Keep the existing card type and preserve compatible entity IDs.
- The legacy scheduler must stop before the new scheduler can issue any command. File presence alone does not establish whether an integration is running.
- Inventory first, take a Home Assistant backup, then validate data before migrating. Never delete or overwrite raw telemetry or original scheduler/milestone stores.
- Preserve absolute timer deadlines, weekly rules, local timezone, consumed occurrences and command history. Do not replay missed or previously consumed actions during import.
- Preserve original and recalculated history separately, including installation boundaries and calibration quality metadata. Do not use installation-specific profiles as universal defaults.
- Keep YAML helpers and legacy entities until their state is migrated and replacement entities are verified. Preserve calibration and archives. No automatic deletion of legacy packages.
- Store new persistent user data outside the update-managed integration directory. Register one frontend resource idempotently.
- Never commit live HA configuration, secrets, telemetry, entity registry or restore-state files.
- Keep migration idempotent and rollback documented; no beta promotion before regression tests and real HA startup/migration checks.

## Stage 1: inventory

The developer tool tools/migration_inventory.py accepts a HA configuration directory and reports legacy file paths, sizes and storage-format warnings. It does not write files, upload data or call HA services. It is not a full HA config validator; it does not detect loaded integrations or prove archive completeness.

Run its tests using:
    python -m unittest discover -s tests -p test_migration_inventory.py -v

## Next stages

1. Import the complete b13 + dev3 source on dev, keeping the LICENSE and current migration files.
2. Consolidate scheduler, history and performance with lifecycle cleanup and configuration-entry setup; replace remaining YAML dependencies with native backend logic.
3. Build migration preview and validated, restart-safe import. Add explicit scheduler ownership checks.
4. Add config flow, entity selectors, frontend registration, Swedish and English translations.
5. Add Marketplace metadata and validation only when the package is self-contained.
6. CI on dev, then beta and practical HA verification before main.

Marketplace reference: https://contributors.home-assistant.io/marketplace/
