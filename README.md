# HA-ClimateCentral

Home Assistant climate control, performance analysis and energy economics.

## 2026.12.0b14 – migration beta

This is a prerelease for practical Home Assistant verification. It packages the
single-domain integration and bundled Lovelace card, numeric COP/EER sensors,
opt-in native telemetry, connectivity and scheduler handover, EnergyInsights
gross prices, quarter-hour price matching and verified historical linkage.

**Keep the existing YAML packages and legacy components installed.** The
integration initially operates in preview mode. No historical writer or
scheduler is automatically retired. Do not remove any legacy files or temporary
COP/EER helpers before verifying their replacements.

See [b14 installation and migration checklist](docs/B14-migration.md) before
installing. The installation can be reversed without deleting telemetry.

## Development history

**2026.12.0b14-dev11** adds explicit native scheduler ownership transfer,
verified snapshot import, durable execution reservations and local timer/rule
actions. Preview remains the default. See [handover](docs/DEV11-scheduler.md),
[roadmap](ROADMAP.md) and [handoff](HANDOFF.md). EnergyInsights integration
is planned separately; existing economics remain unchanged.

**2026.12.0b14-dev10** registers and version-updates the bundled Lovelace
module automatically in storage mode. [Resource handling](docs/DEV10-card-resource.md).
Existing duplicate/unknown resources and YAML mode require manual review.

**2026.12.0b14-dev9** prepares the single-domain HACS layout, bundled icons and
isolated package tests. [Packaging and rollback](docs/DEV9-packaging.md).
Development only. Keep existing HA files and resources in place.

**2026.12.0b14-dev8** adds six numeric COP/EER sensors and a mode-aware header with explicit net/gross labels. See [dev8](docs/DEV8-efficiency.md).

**2026.12.0b14-dev7** adds native cycle/defrost/filter diagnostics, matched active-heating economics and read-only scheduler handover preflight. See [dev7](docs/DEV7-native-diagnostics.md). Legacy remains authoritative; no control activation.

**2026.12.0b14-dev6** adds opt-in native sensor sampling, independently persisted calibration/settings, verified settings import and isolated telemetry with day/week/month replay. See [dev6](docs/DEV6-native-telemetry.md). Legacy control and historical data remain authoritative.

**2026.12.0b14-dev5** adds observed connectivity and outage history, independent meter diagnostics, immutable local migration staging, and matched historical cooling EER. See [dev5](docs/DEV5-migration-connectivity.md). Legacy ownership and the live installation remain unchanged; not a Marketplace installer.

**2026.12.0b14-dev4** adds a single read-only ClimateCentral config entry with migration, scheduler, calendar and performance previews, plus an internally served frontend bundle. See [dev4 preview and validation](docs/DEV4-preview.md). No legacy controls or data are replaced yet.

This is the initial source import of ClimateCentral `2026.12.0b14-dev3` on top of the complete b13 base. It is an experimental development snapshot, not a HACS release. The existing package-based deployment is still supported; see [b13 installation](README.txt) and [dev3 notes](README-b14-dev3.txt).

The snapshot contains the Lyfco-specific example setup, including the estimated field calibration profile and initial milestones. These are installation-specific, not universal defaults for other machines. No collected telemetry, history archives, Home Assistant storage or credentials are included.

## Development workflow

- `dev`: development and regression tests.
- `beta`: tested prerelease builds for practical HA verification.
- `main`: stable releases only.

Promote via pull requests after passing CI; publish a versioned beta only after the packaging and migration work is complete. Do not copy unverified development builds directly into production. Use calendar versioning, e.g. `2026.12.0b14` and `2027.1.0`.

## Source layout

- `custom_components/climatecentral/`: unified integration including the bundled card.
- `legacy/custom_components/`: original scheduler, history and performance sources for existing deployments.
- `packages/lyfco_12k_duo/`: legacy YAML packages and supporting Python code.
- `www/lyfco_12k_duo/`: Lovelace card.
- `tests/`: Python, JavaScript and Chromium mock regression tests.

## Local verification

```sh
python -m pip install -r requirements-test.txt
python -m playwright install chromium
python -m unittest discover -s tests -v
for test in tests/*.cjs; do node "$test" || exit 1; done
node --check www/lyfco_12k_duo/climatecentral-card.js
```

## Migration roadmap

The unified integration has a config flow and a separate native recorder. Finish moving remaining package-dependent features and installation-specific mappings into the unified integration. Implement idempotent migration of existing scheduler rules, timer deadlines, field profiles, telemetry and archives, retaining original data and providing rollback. Register the bundled Lovelace resource without duplicates; test coexistence and removal of legacy components explicitly. Keep both Swedish and English text consistent. A mock browser test does not replace validation in a real Home Assistant installation.

The b14 prerelease is installable via HACS, but is not an automatic migration of legacy configuration.

### DEV12 – EnergyInsights electricity prices

Integration options select the current and monthly **variable gross** price sensors
(defaults: EnergyInsights `sensor.energy_insights_current_gross_price` and
`sensor.energy_insights_monthly_gross_price`). Select a manual or alternative
gross price fallback explicitly; no fallback is selected by default. Zero and
negative prices are valid. No tax, VAT, transfer charge or billing share is added
again. Configure the reference heater wattage and spot/monthly tariff in options.
The separate `sensor.climatecentral_economics_preview` exposes Python results:
instantaneous metered SEK/h, gross/net COP/EER unit costs, LPG and resistive
reference costs, monthly measured energy × monthly variable gross price, source
and calculation time. The card presents these without applying a multiplier.

Native samples carry the observed price and source. Interval costs are matched
only with consecutive valid observations in the same tariff hour, with unchanged
price and source; gaps and boundaries are omitted rather than backfilled.
Matched coverage is exposed alongside costs. Older observations retain their
legacy price basis and separate economy totals. The monthly price archive stores
the last observed estimate per month, not an official invoice/settlement.
Closed months are never repriced with today's price. This does not migrate or
reprice legacy YAML/CSV totals. EnergyInsights whole-home cost/forecast and
monthly net price are not used in device expenses. Real HA verification remains
necessary before beta.

### DEV13 – price intervals and verified history link

New price observations use a quarter-hour policy: equal gross price, source,
contract, tariff versions and transfer rate on both ends, with timestamps in
the same local quarter (including DST offset). Boundary or changed-price
intervals are not guessed; energy remains observed but unpriced. DEV12 raw
records retain their original hour policy. The matched cost and coverage are
separate from the monthly-rate estimate; no double counting or retroactive
repricing. EnergyInsights' explicit price model, when present, determines the
effective contract, with a mismatch warning if configuration differs.

The month archive now persists the active month even if its price is missing,
so clock rollback or late data cannot reopen a closed month. It retains the
last paired price/energy estimate, the most recent observed price separately
and matched native costs separately. These are not invoice settlements.

Optional history linking: stage a verified, quiescent legacy snapshot
(`climatecentral.stage_migration` with `confirm: true`), then enter its
64-character generation hash and an explicit ISO timestamp with offset as
the history cutover in integration options. Choose the cutover where native
recording is sufficiently verified, not an arbitrary time. The economics
sensor's `history` attribute provides current week/month day and total reports
from staged CSV before the cutover and native observations from the cutover
onward. Both sides are clipped by Python, including intervals straddling the
cutover. The staged file checksums and entity identity are verified, and the
original live files, archived calculation snapshots, and native JSONL are
untouched. No combined monetary total is asserted across incompatible price
bases. Legacy and native comparison scenarios remain separate. Remove both
options to disable the linked view.

This is a non-destructive preview path, not authorization to delete legacy
packages or stop their writers. The older calendar and controls remain
available; retiring legacy writers and historical calendar navigation requires
real HA validation and a separate, verified cutover. No beta release authorized.

## 2026.12.0b15 – development candidate

* Economy labels distinguish whole-meter monthly estimates, separately observed
  matched costs and cost per produced kWh. The new telemetry period is explicitly
  marked; absent cooling history is not displayed as zero. Original records,
  calibration and price calculations are unchanged.
* Operation preview provides last reported power, sample age/status and recovery
  diagnostics. Native sample attributes expose temperature source freshness.
  Stale values are diagnostic only, never substituted in performance calculations.
* Optional problem notifications and Wi-Fi recovery are **disabled by default**.
  Configure them in integration options. Notifications can be enabled independently,
  with persistent HA notifications and optionally a named `notify.*` service.
  Notification delivery is best-effort, deduplicated and does not trigger recovery.
* Recovery requires explicitly verified suitably rated switching hardware and
  appliance restart protection, an independent mains switch and fresh power
  meter. Do not enable until these and standby power (including fan-only power above the 20 W cutoff) are verified on the device.
  It requires five minutes of observed unavailable climate, a previously
  observed heat/cool mode and clear fault, at least three minutes of observed
  standby at ≤20 W (power reports no older than 90 seconds), and a reachable
  switch on. One attempt per outage; at least one hour apart, maximum three
  per local day. Default mains-off interval 180 s; only choose 60 s after verifying
  safe compressor rest and model restart protection. Polling samples every minute;
  an off interval may be longer than configured. No HVAC commands are sent.
* Recovery is blocked with an enabled native scheduler or installed legacy
  scheduler. On interrupted recovery/reload, ambiguous switch state, configuration
  change or unconfirmed switching, it stops without automatically energizing the
  appliance; check switch/device manually. Recovery can leave the appliance off.
  Manual restoration of a verified connected/on state clears the failure latch.
  A restart during an outage will not initiate new recovery until a normal
  climate state has been observed. Other independent HA automations controlling
  the same mains switch must not be used concurrently.
* This is a dev candidate, not an approved beta. Real HA test of notification
  services, relay availability, meter reporting, standby threshold and restart
  behavior is required. Existing scheduler, migration and telemetry remain intact.

## 2027.01.0b1 – development candidate

* Live economics shows dimensionless gross/net COP or sensible/total EER
  independently of electricity-price availability, and thermal costs in
  SEK/kWh separately. Invalid, stale, idle or wrong-mode samples remain missing;
  zero/negative net ratios are not pricing divisors. No new historical writer.
* Integration options now have three independent menus: electricity prices,
  problem notifications and Wi-Fi recovery. Existing saved settings are
  preserved when another menu is edited. Notification language: auto (HA
  language), Swedish or English.
* The card's problem-monitoring expander shows active incidents, latest eight
  transitions, delivery status and test result. Up to 100 transitions persist
  in the existing recovery Store. Existing active incident IDs are retained;
  older transitions that were never logged cannot be reconstructed.
* `climatecentral.test_notification` (admin only, exact configured climate
  entity_id) sends through the same notification channels, records a separate
  test result and is limited to one test per 30 seconds; it does not refresh
  recovery inputs, send climate/switch commands or modify incident state.
  Enable notifications first. An accepted delivery means HA accepted the
  service call, not that a phone received it. Pending sends on process restart
  become unknown, never automatically replayed. A missing push destination is
  reported, with persistent HA notification still attempted.
* New simulated year-boundary regression covers December/January Native
  telemetry, weekly aggregate, price boundaries and immutable source files.
  Actual HA December archive/January totals still require verification.
* Automatic power recovery remains opt-in with b15 safety guards unchanged;
  physical verification and scheduler coexistence remain separate work.

## 2027.01.0b2 – telemetry freshness (development candidate)

* **Settings → Devices & services → ClimateCentral → Configure → Telemetry
  freshness**: separate power, inlet and outlet maximum report ages in seconds.
  Default 600 s for existing/new entries; selectable 60–1800 s. Room/outdoor
  temperature remain 900 s. Invalid stored settings conservatively use 180 s.
* Native sampling and Operation preview share validated W/kW and °C/°F readings,
  HA last_reported (last_updated fallback), age limits and diagnostic statuses.
  The card reports observed age / configured maximum. Live economics and the
  header use the validated backend result; six numeric sensors keep their IDs.
  Unavailable, invalid, expired or idle readings never fabricate COP/EER.
* Source age limits are distinct from the 150 s calculated-result age check.
  A longer source window is an estimate, not proof of continuous measurement;
  tune to sensor cadence. Wi-Fi recovery still requires a separate 90 s power
  reading, with all earlier interlocks unchanged.
* Applies to newly observed telemetry only; no historical file rewrite or
  retrospective gap filling. Legacy views still use their own legacy sources.
  Verify both active heat and idle in real HA, including gross/net sensors and
  costs before replacing temporary template sensors. No beta without approval.
