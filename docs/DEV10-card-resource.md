# dev10 · Automated Lovelace resource registration

On successful integration setup, the optional Lovelace storage collection is
loaded using Home Assistant's resource API. One local JS module is registered.
Subsequent startups update the same resource ID when the bundled version
changes. A single existing module at
`/local/lyfco_12k_duo/climatecentral-card.js` (including query versions) is
updated in place. The old file is preserved. No dashboard YAML or dashboard
card instances are edited. Unrelated resources are untouched.

The migration preview sensor exposes `card_url` and `card_resource.status`:

- `created`, `updated`, `current`: normal storage-mode operation.
- `duplicate_conflict`: multiple URLs for the card were detected. Review the
  resource list and retain one known module, then reload ClimateCentral.
- `resource_conflict`: an alternative URL or wrong type was found. Review it
  manually before replacing it.
- `yaml_current`, `yaml_manual`: resource YAML stays under user control.
  In the latter case set the existing card module URL to the reported card_url
  in YAML, or add it once if absent.
- `lovelace_unavailable`, `error`: check the frontend/configuration or log,
  then reload. Telemetry and other backend functions can continue.

After an update reload the browser frontend. Existing `custom:climatecentral-card`
configurations are unchanged. The versioned URL is a cache-buster. Scripts
registered under unrelated filenames cannot be detected automatically.

Rollback: unload/remove the unified integration first so it does not
reconcile again, then restore the previous legacy resource URL (reported as
`previous_url` when updated, or use the known local path above). For a clean
install remove the new bundled resource manually if no dashboard needs it.
Unload/reload intentionally leaves the URL registered; deleting it on every
unload would cause duplicates and break dashboard loading. No files are removed.

Tests cover empty, current, previous-version, legacy and duplicate resources,
unknown URLs, wrong types, YAML and reloads. Full Home Assistant/HACS validation
still needs to be performed in the field. Legacy device control remains unchanged.
