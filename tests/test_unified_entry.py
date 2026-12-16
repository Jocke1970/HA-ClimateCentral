"""Mock HA entry lifecycle and coordinator; no real Core is launched here."""
import asyncio
import importlib
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
from custom_components import climatecentral


def mod(name, **values):
    obj = types.ModuleType(name)
    vars(obj).update(values)
    return obj


class MockCoordinator:
    def __init__(self, hass, logger, **kwargs):
        self.hass = hass
        self.data = None

    async def async_config_entry_first_refresh(self):
        self.data = await self._async_update_data()


class EntryLifecycle(unittest.IsolatedAsyncioTestCase):
    async def test_config_entry_preview_setup_unload_and_readd(self):
        with tempfile.TemporaryDirectory() as td:
            static, forwarded, unloaded = [], [], []
            async def register(paths):
                static.extend(paths)
            async def forward(entry, platforms):
                forwarded.extend(platforms)
            async def unload(entry, platforms):
                unloaded.extend(platforms)
                return True
            async def executor(func, *args):
                return func(*args)
            hass = NS(data={}, config=NS(path=lambda *paths: str(Path(td).joinpath(*paths)),time_zone='Europe/Stockholm',components={'climatecentral_scheduler'}),
                      states={}, services=NS(has_service=lambda *args: False), http=NS(async_register_static_paths=register),
                      async_add_executor_job=executor, config_entries=NS(async_forward_entry_setups=forward, async_unload_platforms=unload))
            entry = NS(data={'entity':'climate.lyfco_12k_duo','fault_entity':'binary_sensor.problem','legacy_history':True})
            mocks = {'homeassistant':mod('homeassistant'), 'homeassistant.components':mod('homeassistant.components'),
                     'homeassistant.components.http':mod('homeassistant.components.http',StaticPathConfig=lambda *args:args),
                     'homeassistant.helpers':mod('homeassistant.helpers'),
                     'homeassistant.helpers.update_coordinator':mod('homeassistant.helpers.update_coordinator',DataUpdateCoordinator=MockCoordinator)}
            # Reimport explicitly under isolated HA mocks, regardless of earlier legacy tests.
            with patch.dict(sys.modules, mocks):
                sys.modules.pop('custom_components.climatecentral.coordinator',None)
                try:
                    self.assertTrue(await climatecentral.async_setup_entry(hass,entry))
                    data=entry.runtime_data.data
                    self.assertEqual(data['migration'][0],'preview')
                    self.assertEqual(data['migration'][1]['legacy_active'],['climatecentral_scheduler'])
                    self.assertFalse(data['scheduler'][1]['ready'])
                    self.assertEqual(data['calendar'][0],'no_data')
                    self.assertEqual(data['performance'][0],'unavailable')
                    self.assertEqual(data['performance'][1]['raw_logging'],'disabled')
                    self.assertEqual(forwarded,['sensor'])
                    self.assertTrue(await climatecentral.async_unload_entry(hass,entry))
                    self.assertEqual(unloaded,['sensor'])
                    self.assertTrue(await climatecentral.async_setup_entry(hass,entry))
                    self.assertEqual(len(static),1)
                    self.assertEqual(static[0][0],'/climatecentral/frontend')
                    self.assertEqual(list(Path(td).iterdir()),[])
                finally:
                    sys.modules.pop('custom_components.climatecentral.coordinator',None)
