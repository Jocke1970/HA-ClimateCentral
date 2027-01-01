"""Select the source entities, never start or modify a climate device."""
import datetime as dt
import re
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector
from .const import DOMAIN
from .freshness import AGE_OPTIONS, DEFAULT_AGE, MIN_AGE, MAX_AGE
from .pricing import price_settings, CURRENT, MONTHLY, PRICE_KEYS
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
        return self.async_show_menu(step_id="init",menu_options=["prices","notifications","recovery","freshness"])

    def merged(self, keys, values):
        return {**{k:v for k,v in self.config_entry.options.items() if k not in keys},**values}

    async def async_step_prices(self, user_input=None):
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
                return self.async_create_entry(title="",data=self.merged((*PRICE_KEYS,"history_generation","history_cutover"),user_input))
        schema=vol.Schema({
            vol.Required("current_price_entity",default=CURRENT):entity("sensor"),
            vol.Required("monthly_price_entity",default=MONTHLY):entity("sensor"),
            vol.Required("fallback_mode",default="none"):selector.SelectSelector(selector.SelectSelectorConfig(options=["none","sensor","manual"],translation_key="fallback_mode")),
            vol.Optional("fallback_price_entity"):entity("sensor"),
            vol.Optional("manual_gross_price"):vol.All(vol.Coerce(float),vol.Range(min=-100,max=10000)),
            vol.Required("price_contract",default="spot"):selector.SelectSelector(selector.SelectSelectorConfig(options=["spot","monthly"],translation_key="price_contract")),
            vol.Optional("history_generation"):str,
            vol.Optional("history_cutover"):str,
            vol.Required("reference_watts",default=1500):vol.All(vol.Coerce(float),vol.Range(min=1,max=100000)),
        })
        return self.async_show_form(step_id="prices",data_schema=self.add_suggested_values_to_schema(schema,user_input if user_input is not None else self.config_entry.options),errors=errors)

    async def async_step_notifications(self,user_input=None):
        errors={}
        keys=("notify_enabled","notify_service","notify_resolved","notify_language")
        if user_input is not None:
            service=str(user_input.get("notify_service") or "").strip()
            if service and not re.fullmatch(r"notify\.[a-z0-9_]+",service):
                errors["notify_service"]="invalid_notify_service"
            elif user_input.get("notify_language","auto") not in ("auto","sv","en"):
                errors["notify_language"]="invalid_notify_service"
            else:
                user_input=dict(user_input,notify_service=service)
                return self.async_create_entry(title="",data=self.merged(keys,user_input))
        schema=vol.Schema({
            vol.Optional("notify_enabled",default=False):bool,
            vol.Optional("notify_service"):str,
            vol.Optional("notify_resolved",default=False):bool,
            vol.Optional("notify_language",default="auto"):selector.SelectSelector(selector.SelectSelectorConfig(options=["auto","sv","en"],translation_key="notify_language")),
        })
        return self.async_show_form(step_id="notifications",data_schema=self.add_suggested_values_to_schema(schema,user_input if user_input is not None else self.config_entry.options),errors=errors)

    async def async_step_recovery(self,user_input=None):
        keys=("recovery_enabled","recovery_hardware_verified","recovery_switch","recovery_power","recovery_off_seconds")
        if user_input is not None:
            return self.async_create_entry(title="",data=self.merged(keys,user_input))
        schema=vol.Schema({
            vol.Optional("recovery_enabled",default=False):bool,
            vol.Optional("recovery_hardware_verified",default=False):bool,
            vol.Optional("recovery_switch"):entity("switch"),
            vol.Optional("recovery_power"):entity("sensor"),
            vol.Optional("recovery_off_seconds",default=180):vol.All(vol.Coerce(int),vol.Range(min=60,max=900)),
        })
        return self.async_show_form(step_id="recovery",data_schema=self.add_suggested_values_to_schema(schema,self.config_entry.options))

    async def async_step_freshness(self,user_input=None):
        keys=tuple(AGE_OPTIONS.values())
        schema=vol.Schema({
            vol.Required(key,default=DEFAULT_AGE):vol.All(vol.Coerce(int),vol.Range(min=MIN_AGE,max=MAX_AGE))
            for key in keys
        })
        if user_input is not None:
            return self.async_create_entry(title="",data=self.merged(keys,schema(user_input)))
        return self.async_show_form(step_id="freshness",data_schema=self.add_suggested_values_to_schema(schema,self.config_entry.options))
