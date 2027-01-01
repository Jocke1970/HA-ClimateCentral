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

    def async_set_updated_data(self, data):
        self.data = data

    async def async_request_refresh(self):
        self.data = await self._async_update_data()


class EntryLifecycle(unittest.IsolatedAsyncioTestCase):
    async def test_config_entry_preview_setup_unload_and_readd(self):
        with tempfile.TemporaryDirectory() as td:
            static, forwarded, unloaded = [], [], []
            callbacks, services, saved = {}, {}, {}
            class MockStore:
                def __init__(self, hass, version, key): self.key=key
                async def async_load(self): return saved.get(self.key)
                async def async_save(self, data): saved[self.key]=data
            class MockResourceStorage:
                def __init__(self):
                    self.items = [{"id": "old", "url": "/local/lyfco_12k_duo/climatecentral-card.js", "type": "module"}]
                    self.updates = 0
                async def async_get_info(self): return {"resources": len(self.items)}
                def async_items(self): return self.items
                async def async_update_item(self, item_id, data):
                    assert item_id == "old"
                    self.items[0].update(data)
                    self.updates += 1
            resources = MockResourceStorage()
            def listen(hass, ids, callback):
                callbacks["changed"]=callback
                return lambda: callbacks.pop("changed",None)
            def started(hass, callback):
                callbacks.setdefault("started",[]).append(callback)
                return lambda: callbacks["started"].remove(callback)
            def stopping(event, callback):
                callbacks["stop"]=callback
                return lambda: callbacks.pop("stop",None)
            def admin(hass, domain, name, handler, **kwargs): services[(domain,name)]=handler
            async def register(paths):
                static.extend(paths)
            async def forward(entry, platforms):
                forwarded.extend(platforms)
            async def unload(entry, platforms):
                unloaded.extend(platforms)
                return True
            async def executor(func, *args):
                return func(*args)
            hass = NS(data={"lovelace":NS(resources=resources)}, config=NS(path=lambda *paths: str(Path(td).joinpath(*paths)),time_zone='Europe/Stockholm',components={'climatecentral_scheduler'}),
                      states={}, services=NS(has_service=lambda *args: False, async_remove=lambda d,n:services.pop((d,n),None)), bus=NS(async_listen_once=stopping), http=NS(async_register_static_paths=register),
                      async_add_executor_job=executor, config_entries=NS(async_forward_entry_setups=forward, async_unload_platforms=unload))
            entry = NS(entry_id='testentry',data={'entity':'climate.lyfco_12k_duo','fault_entity':'binary_sensor.problem','legacy_history':True})
            mocks = {'homeassistant':mod('homeassistant'), 'homeassistant.components':mod('homeassistant.components'),
                     'homeassistant.components.lovelace':mod('homeassistant.components.lovelace'),
                     'homeassistant.components.lovelace.const':mod('homeassistant.components.lovelace.const',LOVELACE_DATA="lovelace"),
                     'homeassistant.components.lovelace.resources':mod('homeassistant.components.lovelace.resources',ResourceStorageCollection=MockResourceStorage),
                     'homeassistant.components.http':mod('homeassistant.components.http',StaticPathConfig=lambda *args:args),
                     'homeassistant.helpers':mod('homeassistant.helpers'),
                     'homeassistant.helpers.update_coordinator':mod('homeassistant.helpers.update_coordinator',DataUpdateCoordinator=MockCoordinator),
                     'homeassistant.helpers.storage':mod('homeassistant.helpers.storage',Store=MockStore),
                     'homeassistant.helpers.event':mod('homeassistant.helpers.event',async_track_state_change_event=listen,async_track_time_interval=lambda *args:lambda:None),
                     'homeassistant.helpers.start':mod('homeassistant.helpers.start',async_at_started=started),
                     'homeassistant.helpers.service':mod('homeassistant.helpers.service',async_register_admin_service=admin),
                     'homeassistant.exceptions':mod('homeassistant.exceptions',HomeAssistantError=RuntimeError),
                     'voluptuous':mod('voluptuous',Schema=lambda value:value,Required=lambda value:value,Optional=lambda value,**kw:value,In=lambda x:x,Coerce=lambda x:x,Range=lambda **kw:kw,All=lambda *x:x)}
            # Reimport explicitly under isolated HA mocks, regardless of earlier legacy tests.
            with patch.dict(sys.modules, mocks):
                sys.modules.pop('custom_components.climatecentral.coordinator',None)
                sys.modules.pop('custom_components.climatecentral.connection_monitor',None)
                sys.modules.pop('custom_components.climatecentral.native_monitor',None)
                try:
                    self.assertTrue(await climatecentral.async_setup_entry(hass,entry))
                    data=entry.runtime_data.data
                    self.assertEqual(data['migration'][0],'preview')
                    self.assertEqual(data['migration'][1]['card_resource']['status'], 'updated')
                    self.assertEqual(resources.items[0]['url'], data['migration'][1]['card_url'])
                    self.assertEqual(resources.updates, 1)
                    self.assertEqual(data['migration'][1]['legacy_active'],['climatecentral_scheduler'])
                    self.assertFalse(data['scheduler'][1]['ready'])
                    self.assertEqual(data['calendar'][0],'no_data')
                    self.assertEqual(data['performance'][0],'communication_unavailable')
                    self.assertEqual(data['performance'][1]['raw_logging'],'disabled')
                    self.assertEqual(data['native'][0],'disabled')
                    self.assertEqual(data['economics'][0],'no_price')
                    self.assertIsNone(data['economics'][1]['data']['lyfco_sek_h'])
                    self.assertEqual(data['economics'][1]['history']['status'],'not_linked')
                    prices=entry.runtime_data.prices
                    current_month=prices.active_month
                    self.assertIn('climatecentral.price_months.testentry',saved)
                    self.assertEqual(saved['climatecentral.price_months.testentry']['active_month'],current_month)
                    self.assertIn('legacy_scheduler_active',data['scheduler'][1]['handover']['blockers'])
                    self.assertIn(('climatecentral','reset_native_filter'),services)
                    self.assertIn(('climatecentral','test_notification'),services)
                    with self.assertRaises(RuntimeError):
                        await services[('climatecentral','test_notification')](NS(data={'entity_id':'climate.other'}))
                    self.assertIn(('climatecentral','configure_native'),services)
                    self.assertIn(('climatecentral','activate_scheduler'),services)
                    self.assertEqual(forwarded,['sensor','binary_sensor'])
                    for callback in list(callbacks['started']): await callback(hass)
                    online=NS(state='heat',attributes={}); offline=NS(state='unavailable',attributes={})
                    hass.states[entry.data['entity']]=online
                    await callbacks['changed'](NS(data={'old_state':None,'new_state':online}))
                    self.assertEqual(entry.runtime_data.connection.report()['status'],'connected')
                    hass.states[entry.data['entity']]=offline
                    await callbacks['changed'](NS(data={'old_state':online,'new_state':offline}))
                    self.assertEqual(entry.runtime_data.connection.report()['today']['outages'],1)
                    self.assertEqual(entry.runtime_data.data['performance'][0],'communication_unavailable')
                    handler=services[('climatecentral','configure_native')]
                    with self.assertRaises(RuntimeError):
                        await handler(NS(data={'confirm':False,'enabled':True}))
                    with self.assertRaises(RuntimeError):
                        await handler(NS(data={'confirm':True,'enabled':True,'settings':{}}))
                    await handler(NS(data={'confirm':True,'enabled':True,'settings':{'sources':{'power':'sensor.power'}}}))
                    native=entry.runtime_data.data['native']
                    self.assertEqual(native[0],'recording')
                    self.assertIsNone(native[1]['data'])
                    paths=list(Path(td).glob('.storage/climatecentral_native/testentry/samples_*.jsonl'))
                    self.assertEqual(len(paths),1)
                    self.assertEqual(len(paths[0].read_text().splitlines()),1)
                    await entry.runtime_data.async_request_refresh()
                    self.assertEqual(len(paths[0].read_text().splitlines()),1)
                    await handler(NS(data={'confirm':True,'enabled':False}))
                    self.assertEqual(entry.runtime_data.data['native'][0],'disabled')
                    reset=services[('climatecentral','reset_native_filter')]
                    with self.assertRaises(RuntimeError): await reset(NS(data={'confirm':False}))
                    await reset(NS(data={'confirm':True}))
                    self.assertIsNotNone(entry.runtime_data.native.filter_reset_at)
                    self.assertEqual(len(paths[0].read_text().splitlines()),1)
                    await callbacks['changed'](NS(data={'old_state':offline,'new_state':offline}))
                    self.assertEqual(entry.runtime_data.connection.report()['today']['outages'],1)
                    self.assertTrue(await climatecentral.async_unload_entry(hass,entry))
                    self.assertEqual(unloaded,['sensor','binary_sensor'])
                    self.assertNotIn(('climatecentral','stage_migration'),services)
                    self.assertNotIn(('climatecentral','configure_native'),services)
                    self.assertNotIn(('climatecentral','activate_scheduler'),services)
                    self.assertNotIn(('climatecentral','reset_native_filter'),services)
                    self.assertNotIn(('climatecentral','test_notification'),services)
                    self.assertNotIn('changed',callbacks)
                    self.assertTrue(await climatecentral.async_setup_entry(hass,entry))
                    self.assertEqual(len(static),1)
                    self.assertEqual(resources.updates,1)
                    self.assertEqual(entry.runtime_data.prices.active_month,current_month)
                    self.assertEqual(entry.runtime_data.data["migration"][1]["card_resource"]["status"],"current")
                    self.assertIsNotNone(entry.runtime_data.data["native"][1]["periods"])
                    self.assertIn(('climatecentral','stage_migration'),services)
                    await climatecentral.async_unload_entry(hass,entry)
                    self.assertEqual(static[0][0],'/climatecentral/frontend')
                    self.assertEqual(entry.runtime_data.native.enabled,False)
                    self.assertIsNotNone(entry.runtime_data.native.filter_reset_at)
                    self.assertTrue(paths[0].exists())
                    self.assertFalse((Path(td)/'packages').exists())
                finally:
                    sys.modules.pop('custom_components.climatecentral.coordinator',None)
