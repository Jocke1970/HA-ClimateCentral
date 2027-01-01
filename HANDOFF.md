# Development handoff

Current authorized release candidate: 2026.12.0b14, prerelease on beta only.
Main remains unchanged. See docs/B14-migration.md. Live HA verification is pending.

Current scope: dev11 scheduler handover. No beta or main publication authorized.
No live HA changes have been performed. Activation requires explicit admin
action after disabling legacy scheduler and verifying a fresh generation.
See docs/DEV11-scheduler.md for operational verification and rollback.

Next required task: implement EnergyInsights input as described in ROADMAP.md.
The new pricing entities and formulas are user-supplied. Until that work is
completed the current legacy price configuration and native matched-heat
economics remain unchanged. Preserve historic economics; avoid duplicate
charges and don't apply current prices to past months.

Keep separate numeric COP/EER sensors from dev8 and the dev10 bundled card
resource registration. HACS release is gated by independent release approval
and real HA testing. Continue the existing dev → CI → beta → main workflow.

### DEV12 (development only)
EnergyInsights variable gross price defaults, explicit fallback and contract
options; economics preview sensor/card; separate native matched gross price
history and durable monthly estimates. Legacy prices and recorded data are
unchanged. No release/tag/beta promotion. Test on HA with native telemetry
enabled, current/monthly price sensors present, and measured monthly energy
configured. Verify zero/negative and unavailable prices, gross/net COP and EER,
LPG comparison, month rollover and provenance. The monthly archive is the last
observed estimate, not final invoicing. Legacy YAML and historical displays retain
their older price basis until migration.

### DEV13 (development only)
Python interval matching uses quarter boundaries for newly recorded
provenance and preserves DEV12 hour-policy replay. Month archive freezes
closed months, including rollover without new-month price. Linked history
options require both generation and explicit offset-aware cutover; staged
legacy files verified by SHA-256, native/legacy display disjoint time windows
and never combine incompatible monetary price bases. Never disable YAML
writers or scheduler automatically. Current week/month linked report provides
daily and period totals; legacy calendar navigation is still retained.
Test unknown/negative/zero price, price model mismatch, tariff window/DST,
restart, month rollover, overlapping data and generation tampering.
Real HA verification and explicit beta approval remain required.

### b15 – development candidate
New recovery.py owns only explicitly enabled recovery and notifications.
Operation preview attrs: meter_diagnostics and recovery; native sample:
source_diagnostics. Existing numeric sensors and history remain unchanged.
Default recovery/notifications off. Five minute disconnect debounce, 90 s
power freshness, 180 s observed <=20 W standby, 180 s mains-off, 300 s reconnect
limit, at most three attempts/day and one per outage, minimum one hour apart.
Require verified hardware and restart behavior; blocked if a scheduler owns
control. Switch command reservations saved before dispatch; interrupted or
ambiguous attempt stops with manual-check outcome (may leave mains off).
No HVAC mode restoration. Notifications independently opt in; optional
notify.* service and resolved notification. Test simulator first; practical
HA check required before enabling recovery. Do not delete legacy data or
publish beta without separate approval.

### 2027.01.0b1 – development candidate
Backend economics adds efficiency_ratios alongside thermal_sek_kwh, same valid
sample and mode guards, independent of price validity. UI separates both fields.
Recovery Store extends existing schema with bounded notification_history,
last_delivery and last_test. No reconstruction of previous incident history.
Notification test uses admin-only service, exact climate target, 30 s cooldown;
only updates existing operation report, no recovery sampling or climate action.
Delivery "accepted" is HA service acceptance, not proof of phone receipt.
Options menu has independent prices/notifications/recovery pages retaining
unrelated options. Language auto/sv/en. Physical tests and actual year-end
archive comparison still pending. No beta promotion without approval.
