# ClimateCentral roadmap

- dev8: numeric COP/EER and live header.
- dev9: single-domain HACS packaging.
- dev10: versioned Lovelace resource management.
- dev11: explicit scheduler migration, exclusive writer, local timer and schedule.
- dev12: EnergyInsights price integration and Python economics (below).
- dev13: verified economic history link, interval coverage and month archive guards.
- b14: approved migration prerelease; verify in real HA before disabling legacy authors or considering main.

## EnergyInsights economics (requested 2026-12-19)

Primary default: sensor.energy_insights_current_gross_price (SEK/kWh).
Monthly estimate: sensor.energy_insights_monthly_gross_price (SEK/kWh).
Optional informational sensors: sensor.energy_insights_monthly_net_price,
sensor.energy_insights_monthly_cost, sensor.energy_insights_monthly_forecast.
The last two represent the wider EnergyInsights bill, not ClimateCentral device
energy; do not add them to device drift costs. Never multiply gross by VAT,
debiteringsandel or fees again. Fixed/demand charges excluded.

- Entity selectors for primary, monthly and explicitly selected alternative
  gross price; manual gross fallback only when explicitly selected. Unknown,
  unavailable, stale and incorrect units are missing; zero and negative valid.
- Python calculates SEK/h = measured W / 1000 * price, direct resistance
  SEK/h using configured reference watts, direct SEK/kWh = gross price.
- Gross/net heat COP and sensible/total cooling EER (W/W) remain separate.
  Unit thermal costs require strictly positive ratio. Gas fuel and blower
  economics use exactly the same price basis; preserve existing gas assumptions.
- Report source, timestamp, price type, estimate/actual basis and unmatched
  coverage. Monthly estimate uses device measured monthly kWh * current month's
  monthly gross price. Store per-month final prices separately, never
  recompute completed months using today's price. For spot contracts prioritize
  matched interval cost; historical thermal cost is matched cost / matched
  thermal energy. Leave historical records and previously used prices intact.
- Move current cost calculations out of JS. Native minute records already store
  price_sek_kwh and native_economy.py matches active heat intervals. Extend the
  same pipeline for actual consumed energy and cooling without duplicate charges.
- Inventory: the existing legacy YAML packages still calculate prices and costs;
  card _costData computes multiplier/addon, COP and gas costs in JS, and
  _costSection/_analyticsSummary consume them. Native observe() reads one
  optional electricity_price, import_settings() defaults to Nordpool, and
  native_economy uses recorded raw prices. Legacy comparison/net/history paths
  must preserve snapshots and be separately identified; don't overwrite history.
- Tests: correct source and fallback, missing/zero/negative, units, gross vs net,
  inactive/defrost, cooling humidity, gas cost, monthly boundaries and price
  revision, restart, matched intervals, no double markup; JS rendering only.

DEV12 implementation: configurable primary/optional fallback price sources,
Python live economics, native matched gross price intervals and independent
monthly estimates archive. Remaining: real HA testing, verify source timing and
coverage (including quarter-hour tariff transitions), closed-month settlement
reconciliation if authoritative historical prices become available, and eventual
retirement of legacy YAML/CSV price paths through verified migration.

- DEV13: quarter-hour provenance, versioned interval policy, monthly
  archive rollover guard, separate matched cost/coverage and explicit
  verified legacy/native history link with disjoint ownership windows.
  No live data or legacy files modified. Remaining: real HA testing,
  confirm actual EnergyInsights updates around quarter boundaries and
  tariff changes, compare linked report against original calendar,
  validate settings and native history before disabling legacy authors,
  complete legacy calendar/milestone migration and final invoiced
  settlement if authoritative historical prices are available.

## b15 backlog — automatic connection recovery (requested 2026-12-21)

- [ ] Optional, disabled-by-default Python Wi-Fi recovery via explicitly configured
  independent mains switch and power sensor. Trigger only after sustained confirmed
  climate disconnection (proposed 5 min), never merely unknown state or a fault code.
- [ ] Observe actual power independently of climate connectivity; persist last
  detected compressor start/stop and elapsed idle time. Wait for a naturally
  completed cycle and confirmed standby with sufficiently fresh valid power;
  never interrupt compressor or fan operation, act on stale readings, or energize
  an intentionally switched-off appliance. Require the switch to be reachable and
  on, and distinguish confirmed standby from missing/unchanged telemetry.
- [ ] Require suitable switching hardware and verified model-specific restart
  protection before activation. Configurable mains-off time: proposed conservative
  default 3 min; 60 s optional only after sufficient verified compressor rest and
  verified restart protection. Verify switch off/on transitions; wait up to 5 min
  for reconnection, with no unsolicited HVAC command or mode restoration.
- [ ] Persist recovery phase/deadlines, attempts and outcomes; reconcile HA restart
  conservatively, respect manual overrides and avoid conflicting scheduler commands.
  Proposed cooldown 60 min, max 3 attempts per local day. Stop/notify on failure
  or ambiguous state, no retry loop. Never switch when relay unavailable.
- [ ] Diagnostics and compact card presentation (Python calculates; JS presents):
  recovery enabled, waiting reason, last compressor stop, last recovery, attempts,
  successes/failures, and connection status. Regression tests for disconnection,
  spontaneous reconnect, active/stale meter, switch loss, manual off, restart,
  limits, and successful/failed recovery; real HA verification before beta.

## b15 backlog — problem notifications (requested 2026-12-23)

- [ ] Optional configurable HA notifications, independent of automatic recovery;
  support HA persistent notifications and an explicitly selected notify destination
  (e.g. HA Companion mobile app). Disabled until explicitly configured.
- [ ] Notify on a confirmed device fault (incl. known FT/full tank code), sustained
  loss of climate connectivity, unavailable mains switch when recovery is needed,
  or failed/blocked recovery. Distinguish communication loss from device faults
  and stale/unknown data; do not treat normal standby as a problem.
- [ ] Include device name, time, fault code or diagnostic reason, current/last known
  operating status with freshness, and recovery outcome when applicable. Optional
  recovery notification when contact returns or a confirmed fault clears.
- [ ] Deduplicate per incident, debounce transient disconnects, persist incident
  state/cooldown across HA restarts, and avoid repeated notifications on every poll.
  Test fault/clear, disconnect/reconnect, recovery success/failure, notification
  service failure and restart. Notification failures must not trigger power cycling.

### b15 development implementation

- [x] Economy labels, observed-period separation, missing cooling suppression,
  and source freshness diagnostics (no relaxation of historical validity).
- [x] Opt-in notifications with persistent incident deduplication and optional
  notify service; FT, confirmed disconnect and blocked/failed recovery.
- [x] Guarded recovery state machine, independently chosen relay/meter, durable
  command reservations, observed compressor transitions, bounded attempts,
  conservative restart/manual override behavior and card status.
- [ ] Verify on the physical installation with notifications first, then confirm
  power reports/standby, switch ratings, compressor rest and restart protection.
  Schedule coexistence is intentionally blocked in this candidate; evaluate
  integrated ownership later. Polling cannot establish continuous physical
  operation between samples. No beta promotion without explicit approval.

## 2027.01.0b1 (January development)

- [x] Separate live COP/EER from variable thermal cost, preserve missing data,
  signed ratios and dynamic ratio colors; render backend values only.
- [x] Notification Center expander with active incident identities, bounded
  persisted history, per-channel service acceptance/failure, test action,
  Swedish/English language selection and independent configuration menus.
- [x] Simulated December/January rollover and week/calendar matched pricing
  coverage; previous-period records remain immutable.
- [ ] Verify actual HA settings and mobile notification delivery using test action.
- [ ] Verify December closed archive, January totals and native calendar with
  actual HA data; confirm integrated numeric COP/EER sensors during operation.
- [ ] Physical automatic recovery verification and scheduler ownership;
  no relaxation of the b15 guards.
- [ ] Complete remaining legacy migration and scheduler verification before main.

## 2027.01.0b2 (development)

- [x] Configurable power/inlet/outlet source freshness, default 600 s,
  selectable 60–1800 s; common validation and source-age diagnostics.
- [x] Live economics, native telemetry and operation use consistent source
  policies; preserve 150 s result-age guard, existing COP/EER sensor IDs and
  90 s independent recovery guard. No retrospective history changes.
- [x] Regression reproduces 270 s power and 503 s inlet reports, tests both
  modes, idle, unavailable, wrong units, stale/future data and cutoff boundaries.
- [ ] Real HA verification: adjust settings to reporting cadence, check live
  gross/net ratios and SEK/h during heating, then idle suppression. Confirm
  numeric replacements before removing any templates. Cooling field validation
  remains pending. Separate approval required for beta.
