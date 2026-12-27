"""Select the source entities, never start or modify a climate device."""
import datetime as dt
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector
from .const import DOMAIN
from .pricing import price_settings, CURRENT, MONTHLY
from .economy_history import history_settings, verified_history


def entity(domain):
    return selector.EntitySelector(selector.EntitySelectorConfig(domain=domain))


class ClimateCentralConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    def async_get_options_flow(config_entry):
        return PriceOptionsFlow()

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


class PriceOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        errors={}
        if user_input is not None:
            try:
                price_settings(user_input)
                link=history_settings(user_input)
                if link is not None:
                    generation,cutover=link
                    if cutover>dt.datetime.now(dt.timezone.utc).timestamp():
                        raise ValueError("Future cutover")
                    await self.hass.async_add_executor_job(verified_history,self.hass.config.path(),self.config_entry.entry_id,self.config_entry.data["entity"],generation)
            except (OSError,ValueError,TypeError,KeyError):
                errors["base"]="invalid_price"
            else:
                return self.async_create_entry(title="",data=user_input)
        schema=vol.Schema({
            vol.Required("current_price_entity",default=CURRENT):entity("sensor"),
            vol.Required("monthly_price_entity",default=MONTHLY):entity("sensor"),
            vol.Required("fallback_mode",default="none"):selector.SelectSelector(selector.SelectSelectorConfig(options=["none","sensor","manual"],translation_key="fallback_mode")),
            vol.Optional("fallback_price_entity"):entity("sensor"),
            vol.Optional("manual_gross_price"):vol.All(vol.Coerce(float),vol.Range(min=-100,max=10000)),
            vol.Required("price_contract",default="spot"):selector.SelectSelector(selector.SelectSelectorConfig(options=["spot","monthly"],translation_key="price_contract")),
            vol.Optional("history_generation"):str,
            vol.Optional("history_cutover"):str,
            vol.Optional("recovery_enabled",default=False):bool,
            vol.Optional("recovery_hardware_verified",default=False):bool,
            vol.Optional("recovery_switch"):entity("switch"),
            vol.Optional("recovery_power"):entity("sensor"),
            vol.Optional("recovery_off_seconds",default=180):vol.All(vol.Coerce(int),vol.Range(min=60,max=900)),
            vol.Optional("notify_enabled",default=False):bool,
            vol.Optional("notify_service"):str,
            vol.Optional("notify_resolved",default=False):bool,
            vol.Required("reference_watts",default=1500):vol.All(vol.Coerce(float),vol.Range(min=1,max=100000)),
        })
        return self.async_show_form(step_id="init",data_schema=self.add_suggested_values_to_schema(schema,user_input if user_input is not None else self.config_entry.options),errors=errors)
