# dev11 · Native timer and scheduler handover

Development only. Installation is passive by default. HA operates both timer
and weekly scheduling locally, using the existing rule engine and service
confirmation. The machine's internal timer is not controlled by this migration.

## Explicit cutover (future beta test)
1. Back up HA and record existing timer and schedule settings. Disable the
   legacy scheduler in configuration (not merely the dashboard) and restart HA.
   Preserve its storage file and all YAML/history. Verify any live device safety
   automation is unchanged. For units with switched mains, configure the
   optional main power switch in the unified entry before activation.
2. Run `climatecentral.stage_migration` with confirm=true once legacy writers
   are quiescent. Activation requires the scheduler file in the verified
   generation and exact byte equality with current legacy storage.
3. Call `climatecentral.activate_scheduler` with confirm=true and that generation.
   The native file is separate; future absolute timer deadline and rule occurrence
   markers are retained. Past deadlines and reserved executions are never replayed.
   Rules become eligible only for future occurrences.
4. The preview sensor's nested `native` data reports ownership, ready, errors,
   timer, rules and last execution. The card sends actions to the native domain
   only if this device has imported native ownership and legacy is absent.
   Otherwise the legacy card path continues unchanged.
5. Native scheduler resumes after HA restart when persisted enabled and no legacy
   scheduler is present; downtime events expire. Commands are reserved durably
   before sending, validated against capabilities, blocked on faults/unavailable
   starts, and confirmed against reported state. No retry on unconfirmed result.
6. Rollback: call `climatecentral.deactivate_scheduler` with confirm=true first.
   It sends no device command. Disable/unload unified integration if desired.
   Before re-enabling legacy, verify and reconcile its old timer/rules manually
   to avoid replay of an old pending event. Never run both schedulers together.
   Native edits are not written back to legacy storage.

The automatic conflict guard checks legacy domain/data/services at activation,
startup and each execution. Existing installs continue using legacy until the
explicit handover. The migrated adapter uses LOW/HIGH fan modes and established
60/60/300 s grace windows. Existing entry mapping changes currently require
reconfiguration. Real HA service/device validation is still required.
