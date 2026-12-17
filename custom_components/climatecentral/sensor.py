"""Separate preview entities; never replace the legacy card's entity IDs."""
from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

NAMES = {"operation": ("Operation preview", "mdi:engine-outline"),
         "migration": ("Migration preview", "mdi:clipboard-check-outline"), "scheduler": ("Scheduler preview", "mdi:calendar-clock"),
         "native": ("Native telemetry", "mdi:chart-timeline-variant"),
         "calendar": ("Calendar preview", "mdi:calendar-month"), "performance": ("Performance preview", "mdi:gauge")}


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([PreviewSensor(entry, key) for key in NAMES])


class PreviewSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = False
    _unrecorded_attributes = frozenset({"data", "cooling", "milestones", "rules", "history", "last", "timer", "sample", "periods", "settings", "diagnostics", "filter"})

    def __init__(self, entry, key):
        super().__init__(entry.runtime_data)
        self.key = key
        name, icon = NAMES[key]
        self._attr_name = f"ClimateCentral {name}"
        self._attr_icon = icon
        self._attr_unique_id = f"{entry.entry_id}_{key}_preview"
        self._attr_suggested_object_id = "climatecentral_native_telemetry" if key == "native" else f"climatecentral_{key}_preview"

    @property
    def native_value(self):
        return self.coordinator.data[self.key][0]

    @property
    def extra_state_attributes(self):
        return self.coordinator.data[self.key][1]
