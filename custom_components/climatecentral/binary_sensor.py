"""Connectivity is different from the device's fault indication."""
from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ConnectivitySensor(entry)])


class ConnectivitySensor(CoordinatorEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_name = "ClimateCentral Connectivity"
    _attr_has_entity_name = False
    _unrecorded_attributes = frozenset({"today", "month", "active_outage", "last_outage"})

    def __init__(self, entry):
        super().__init__(entry.runtime_data)
        self._attr_unique_id = entry.entry_id + "_connectivity"
        self._attr_suggested_object_id = ("climatecentral_lyfco_connectivity"
            if entry.data["entity"] == "climate.lyfco_12k_duo" else "climatecentral_connectivity")

    @property
    def available(self):
        # Unknown is an available binary sensor with no known on/off value.
        return True

    @property
    def is_on(self):
        state = self.coordinator.connection.report()["status"]
        return True if state == "connected" else False if state == "disconnected" else None

    @property
    def extra_state_attributes(self):
        return self.coordinator.connection.report()
