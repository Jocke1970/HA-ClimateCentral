"""Options pages preserve unrelated values; lightweight HA form adapter."""
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace as NS

class Flow:
    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__()
    def async_create_entry(self, **kwargs): return kwargs
    def async_show_menu(self, **kwargs): return kwargs
    def async_show_form(self, **kwargs): return kwargs
    def add_suggested_values_to_schema(self, schema, values): return schema

def module(name, **kwargs):
    m=types.ModuleType(name)
    vars(m).update(kwargs)
    return m

class Schema(dict):
    def __call__(self, values): return dict(values)


class OptionsTest(unittest.IsolatedAsyncioTestCase):
    async def test_independent_pages(self):
        selector=NS(EntitySelector=lambda x:x,EntitySelectorConfig=lambda **x:x,
                    SelectSelector=lambda x:x,SelectSelectorConfig=lambda **x:x)
        vol=module("voluptuous",Schema=Schema,Required=lambda x,**kw:x,Optional=lambda x,**kw:x,All=lambda *x:x,Coerce=lambda x:x,Range=lambda **x:x)
        ha=module("homeassistant",config_entries=NS(ConfigFlow=Flow,OptionsFlow=Flow))
        helpers=module("homeassistant.helpers",selector=selector)
        spec=importlib.util.spec_from_file_location("custom_components.climatecentral._config_flow_test",Path(__file__).parents[1]/"custom_components/climatecentral/config_flow.py")
        with patch.dict(sys.modules,{"homeassistant":ha,"homeassistant.helpers":helpers,"voluptuous":vol}):
            mod=importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            flow=mod.PriceOptionsFlow()
            original={"current_price_entity":"sensor.price","price_contract":"monthly","reference_watts":1337,
                      "notify_enabled":True,"notify_service":"notify.mobile_app_x","notify_resolved":True,
                      "recovery_enabled":False,"recovery_switch":"switch.mains","power_max_age_seconds":450}
            flow.config_entry=NS(options=original)
            self.assertEqual((await flow.async_step_init())["menu_options"],["prices","notifications","recovery","freshness"])
            result=(await flow.async_step_notifications({"notify_enabled":True,"notify_service":"notify.other","notify_language":"sv","notify_resolved":False}))["data"]
            self.assertEqual(result["reference_watts"],1337)
            self.assertEqual(result["recovery_switch"],"switch.mains")
            self.assertEqual(result["notify_service"],"notify.other")
            self.assertIn("notify_service",(await flow.async_step_notifications({"notify_service":"switch.bad"}))["errors"])
            result=(await flow.async_step_recovery({"recovery_enabled":False,"recovery_off_seconds":180}))["data"]
            self.assertEqual(result["notify_service"],original["notify_service"])
            self.assertNotIn("recovery_switch",result)
            result=(await flow.async_step_prices({"current_price_entity":"sensor.next","monthly_price_entity":"sensor.monthly","fallback_mode":"none","price_contract":"spot","reference_watts":1500}))["data"]
            self.assertEqual(result["notify_service"],original["notify_service"])
            self.assertEqual(result["recovery_switch"],"switch.mains")
            self.assertEqual(original["reference_watts"],1337)
            self.assertEqual(result["power_max_age_seconds"],450)
            result=(await flow.async_step_freshness({"power_max_age_seconds":600,"inlet_max_age_seconds":900,"outlet_max_age_seconds":180}))["data"]
            self.assertEqual(result["power_max_age_seconds"],600)
            self.assertEqual(result["inlet_max_age_seconds"],900)
            self.assertEqual(result["notify_service"],original["notify_service"])
            self.assertEqual(result["recovery_switch"],"switch.mains")
            self.assertEqual(result["reference_watts"],1337)
