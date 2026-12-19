# dev9 · HACS packaging preview

The repository now follows the [single-integration layout](https://www.hacs.xyz/docs/publish/integration/).
Only `custom_components/climatecentral/` is the HACS payload. It includes the
config flow, sensors, local engines, translations, brand icons and versioned
card. The root `hacs.json` uses directory installation without a zip asset.

## Existing installations

Leave the existing HA directories, packages, scheduler, dashboards, telemetry
and storage in place. The source move to `legacy/custom_components/` is only
in Git. The three historical domains still use their original names and HA
paths. HACS updates to the unified integration will not update those copies.
The examples in the repository root are not installed as configuration.

## Test plan for a future beta

1. Use a test HA instance with a backup. Check that the release offered by
   HACS matches the intended beta before installation. No dev9 release is published.
2. Confirm only `custom_components/climatecentral/` is added. Restart HA and
   add ClimateCentral once. Check the migration preview version and target.
3. For an isolated dashboard, use the module URL in the migration preview's
   `card_url`. If a local ClimateCentral card already exists, record its URL and
   avoid loading both copies. Both register the same custom element. The
   integration does not edit resources automatically. The card can still
   operate the device through existing HA services when a user presses controls.
4. Check native sampling separately using [dev6](DEV6-native-telemetry.md)
   and [dev8](DEV8-efficiency.md). Verify the existing scheduler remains the
   only active scheduler. Compare original history before and after reload.
5. For rollback, restore any changed dashboard resource, unload the unified
   integration and restart HA. Preserve native recordings and staged snapshots.
   Leave the existing scheduler and packages installed.

CI checks the directory layout, asset dimensions and version matches, then
runs a mocked HA setup, unload and re-add from a temporary copy containing
only the integration. This does not exercise a live HACS download or HA Core.
Automatic resource management, final data migration and scheduler ownership
transfer remain open before a production rollout.
