"""Unified config entry, deliberately read-only during migration preview."""
from pathlib import Path
from .const import DOMAIN


async def async_setup_entry(hass, entry):
    from homeassistant.components.http import StaticPathConfig
    from .coordinator import PreviewCoordinator

    domain_data = hass.data.setdefault(DOMAIN, {})
    if not domain_data.get("static_registered"):
        await hass.http.async_register_static_paths([
            StaticPathConfig("/climatecentral/frontend", str(Path(__file__).parent / "frontend"), False)
        ])
        domain_data["static_registered"] = True
    coordinator = PreviewCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, ["sensor"])
    return True


async def async_unload_entry(hass, entry):
    # Coordinator stops polling when its final entity listener is removed.
    # Static URL stays registered once per HA process; no dashboard edits made.
    return await hass.config_entries.async_unload_platforms(entry, ["sensor"])
