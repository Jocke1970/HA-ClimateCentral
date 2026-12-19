"""Select the source entities, never start or modify a climate device."""
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector
from .const import DOMAIN


def entity(domain):
    return selector.EntitySelector(selector.EntitySelectorConfig(domain=domain))


class ClimateCentralConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        errors = {}
        if user_input is not None:
            # Raw CSV and helper IDs belong to one explicitly confirmed installation.
            if user_input.get("legacy_history") and user_input.get("entity") != "climate.lyfco_12k_duo":
                errors["legacy_history"] = "legacy_target_mismatch"
            elif user_input.get("telemetry_entity") and user_input.get("telemetry_entity") == user_input.get("defrost_entity"):
                errors["base"] = "duplicate_source"
            else:
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title="ClimateCentral", data=user_input)
        schema = vol.Schema({
            vol.Required("entity"): entity("climate"),
            vol.Required("fault_entity"): entity("binary_sensor"),
            vol.Optional("telemetry_entity"): entity("sensor"),
            vol.Optional("defrost_entity"): entity("sensor"),
            vol.Optional("legacy_history", default=False): bool,
            vol.Optional("main_power_entity"): entity("switch"),
            vol.Optional("power_entity"): entity("sensor"),
            vol.Optional("energy_daily_entity"): entity("sensor"),
            vol.Optional("energy_monthly_entity"): entity("sensor"),
            vol.Optional("compressor_threshold", default=300): vol.All(vol.Coerce(int), vol.Range(min=100, max=2000)),
        })
        return self.async_show_form(step_id="user", data_schema=self.add_suggested_values_to_schema(schema, user_input or {}), errors=errors)
