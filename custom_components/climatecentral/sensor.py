"""Separate preview entities; never replace the legacy card's entity IDs."""
import math
import time

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.helpers.update_coordinator import CoordinatorEntity

NAMES = {"economics": ("Economics preview", "mdi:cash-multiple"), "operation": ("Operation preview", "mdi:engine-outline"),
         "migration": ("Migration preview", "mdi:clipboard-check-outline"), "scheduler": ("Scheduler preview", "mdi:calendar-clock"),
         "native": ("Native telemetry", "mdi:chart-timeline-variant"),
         "calendar": ("Calendar preview", "mdi:calendar-month"), "performance": ("Performance preview", "mdi:gauge")}


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([PreviewSensor(entry, key) for key in NAMES] +
                       [EfficiencySensor(entry, key) for key in RATIOS])


class PreviewSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = False
    _unrecorded_attributes = frozenset({"data", "cooling", "milestones", "rules", "history", "last", "timer", "sample", "periods", "settings", "diagnostics", "filter", "archive", "recovery"})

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


RATIOS = {
    "cop_gross": ("heat", "gross_sensible_ratio"),
    "cop_net": ("heat", "net_sensible_ratio"),
    "eer_gross": ("cool", "gross_sensible_ratio"),
    "eer_net": ("cool", "net_sensible_ratio"),
    "eer_total_gross": ("cool", "gross_total_ratio"),
    "eer_total_net": ("cool", "net_total_ratio"),
}


class EfficiencySensor(CoordinatorEntity, SensorEntity):
    """Instantaneous dimensionless ratios from the native sample only."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 2
    _attr_icon = "mdi:gauge"

    def __init__(self, entry, key):
        super().__init__(entry.runtime_data)
        self.mode, self.field = RATIOS[key]
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_suggested_object_id = f"climatecentral_{key}"

    @property
    def native_value(self):
        status, attrs = self.coordinator.data["native"]
        result = attrs.get("data") or {}
        if (status != "recording" or not attrs.get("enabled")
                or result.get("mode") != self.mode or result.get("reason") != "ready"
                or result.get("compressor_est") is not True):
            return None
        stamp, value = result.get("ts"), result.get(self.field)
        if not all(type(v) in (float, int) and math.isfinite(v) for v in (stamp, value)):
            return None
        return value if -30 <= time.time() - stamp <= 150 else None
