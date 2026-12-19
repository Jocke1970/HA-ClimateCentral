"""Sensor platform smoke test with real native heat and cool calculations."""
import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
from test_native import NOW, ENTITY, FAULT, SETTINGS, states, observe


class CoordinatorEntity:
    def __init__(self, coordinator):
        self.coordinator = coordinator


class Ratios(unittest.IsolatedAsyncioTestCase):
    async def test_native_sensors(self):
        spec = importlib.util.spec_from_file_location("platform_dev8", Path(__file__).resolve().parents[1] /
                                                     "custom_components/climatecentral/sensor.py")
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {
            "homeassistant.components.sensor": NS(SensorEntity=object, SensorStateClass=NS(MEASUREMENT="measurement")),
            "homeassistant.helpers.update_coordinator": NS(CoordinatorEntity=CoordinatorEntity),
        }):
            spec.loader.exec_module(module)
        coordinator = NS(data={})
        entities = []
        await module.async_setup_entry(None, NS(entry_id="abc", runtime_data=coordinator), entities.extend)
        sensors = {e._attr_translation_key:e for e in entities if isinstance(e, module.EfficiencySensor)}
        self.assertEqual(len(sensors), 6)
        self.assertEqual(len({e._attr_unique_id for e in entities}), len(entities))
        with patch.object(module.time, "time", return_value=NOW.timestamp()):
            for mode in ("heat", "cool"):
                _, _, result = observe(states(NOW, mode), ENTITY, FAULT, SETTINGS, NOW, {"status":"connected"})
                attrs = {"enabled":True, "data":result}
                coordinator.data["native"] = ("recording", attrs)
                self.assertIsNotNone(result["net_sensible_ratio"])
                for key in ("gross", "net"):
                    prefix = "cop" if mode == "heat" else "eer"
                    self.assertEqual(sensors[f"{prefix}_{key}"].native_value, result[f"{key}_sensible_ratio"])
                    other = "eer" if mode == "heat" else "cop"
                    self.assertIsNone(sensors[f"{other}_{key}"].native_value)
                    self.assertIsNone(sensors[f"eer_total_{key}"].native_value)
            result.update(gross_total_ratio=2.8, net_total_ratio=2.1, net_sensible_ratio=None)
            self.assertEqual(sensors["eer_total_net"].native_value, 2.1)
            self.assertEqual(sensors["eer_total_gross"].native_value, 2.8)
            self.assertIsNone(sensors["eer_net"].native_value)
            for change in ({"reason":"defrost"}, {"compressor_est":False}, {"ts":NOW.timestamp()-151}):
                attrs["data"] = dict(result, **change)
                self.assertTrue(all(e.native_value is None for e in sensors.values()))
            attrs["data"] = None
            self.assertTrue(all(e.native_value is None for e in sensors.values()))
