"""Unified config entry, deliberately read-only during migration preview."""
from pathlib import Path
import asyncio
from .const import DOMAIN


async def async_setup_entry(hass, entry):
    from homeassistant.components.http import StaticPathConfig
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers.service import async_register_admin_service
    import voluptuous as vol
    from .staging import stage, latest_stage, capture_legacy_states
    from .coordinator import PreviewCoordinator
    from .card_resource import async_sync_card
    from .native_scheduler import install_scheduler

    domain_data = hass.data.setdefault(DOMAIN, {})
    if not domain_data.get("static_registered"):
        await hass.http.async_register_static_paths([
            StaticPathConfig("/climatecentral/frontend", str(Path(__file__).parent / "frontend"), False)
        ])
        domain_data["static_registered"] = True
    coordinator = PreviewCoordinator(hass, entry)
    try:
        coordinator.staged = await hass.async_add_executor_job(latest_stage, hass.config.path(), entry.entry_id, entry.data["entity"])
    except (OSError, ValueError):
        coordinator.staged = {"status": "invalid_stage", "control_enabled": False}
    await coordinator.native.load()
    await coordinator.prices.load()
    await coordinator.recovery.load()
    await coordinator.connection.load()
    try:
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(entry, ["sensor", "binary_sensor"])
    except BaseException:
        await coordinator.connection.stop()
        await coordinator.native.stop()
        raise
    coordinator.card_resource = await async_sync_card(hass)
    # Publish immediately, then keep the result in subsequent coordinator refreshes.
    data = dict(coordinator.data)
    state, attrs = data["migration"]
    data["migration"] = (state, dict(attrs, card_resource=coordinator.card_resource))
    coordinator.async_set_updated_data(data)
    await install_scheduler(hass, entry, coordinator)
    stage_lock = asyncio.Lock()

    async def stage_migration(call):
        if call.data.get("confirm") is not True:
            raise HomeAssistantError("Confirm staging an immutable local migration snapshot")
        async with stage_lock:
            try:
                legacy = entry.data.get("legacy_history", False)
                captured = capture_legacy_states(hass.states) if legacy else None
                result = await hass.async_add_executor_job(stage, hass.config.path(), entry.entry_id,
                                                           entry.data["entity"], legacy, captured)
            except (OSError, ValueError, TypeError, KeyError) as err:
                raise HomeAssistantError(str(err)) from err
            coordinator.staged = result
            await coordinator.async_request_refresh()
    async_register_admin_service(hass, DOMAIN, "stage_migration", stage_migration,
                                 schema=vol.Schema({vol.Required("confirm"): bool}))
    async def configure_native(call):
        if call.data.get("confirm") is not True:
            raise HomeAssistantError("Confirm separate shadow recording settings")
        try:
            await coordinator.native.configure(call.data["enabled"], call.data.get("settings"), call.data.get("generation"))
        except (OSError, ValueError, TypeError, KeyError) as err:
            raise HomeAssistantError(str(err)) from err
        await coordinator.async_request_refresh()
    async_register_admin_service(hass, DOMAIN, "configure_native", configure_native,
                                 schema=vol.Schema({vol.Required("confirm"): bool, vol.Required("enabled"): bool,
                                                    vol.Optional("settings"): dict, vol.Optional("generation"): str}))
    async def reset_native_filter(call):
        if call.data.get("confirm") is not True:
            raise HomeAssistantError("Confirm resetting only the native filter counter")
        import time
        try:
            await coordinator.native.reset_filter(time.time())
        except (OSError,ValueError,TypeError) as err:
            raise HomeAssistantError(str(err)) from err
        await coordinator.async_request_refresh()
    async_register_admin_service(hass,DOMAIN,"reset_native_filter",reset_native_filter,
                                 schema=vol.Schema({vol.Required("confirm"):bool}))
    async def test_notification(call):
        if call.data.get("entity_id") != entry.data["entity"]:
            raise HomeAssistantError("ClimateCentral notification target mismatch")
        try:
            await coordinator.recovery.test_notification()
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        coordinator.notification_changed()
    async_register_admin_service(hass,DOMAIN,"test_notification",test_notification,
                                 schema=vol.Schema({vol.Required("entity_id"):str}))
    return True


async def async_unload_entry(hass, entry):
    # Coordinator stops polling when its final entity listener is removed.
    # Static URL and Lovelace entry remain registered across reloads.
    unloaded = await hass.config_entries.async_unload_platforms(entry, ["sensor", "binary_sensor"])
    if unloaded:
        from .native_scheduler import SCHEDULER_SERVICES
        await entry.runtime_data.scheduler.close()
        for name in SCHEDULER_SERVICES:
            hass.services.async_remove(DOMAIN,name)
        hass.services.async_remove(DOMAIN, "stage_migration")
        hass.services.async_remove(DOMAIN, "configure_native")
        hass.services.async_remove(DOMAIN, "reset_native_filter")
        hass.services.async_remove(DOMAIN, "test_notification")
        await entry.runtime_data.native.stop()
        await entry.runtime_data.connection.stop()
    return unloaded
