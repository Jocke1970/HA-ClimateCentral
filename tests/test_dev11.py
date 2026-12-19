import asyncio
import json
from pathlib import Path
import tempfile
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch, AsyncMock
from custom_components.climatecentral.staging import stage
import sys
import types
with patch.dict(sys.modules, {"homeassistant.exceptions":NS(HomeAssistantError=RuntimeError)}):
    from custom_components.climatecentral import native_scheduler as ns

ENTITY="climate.lyfco_12k_duo"

class SchedulerMigration(unittest.IsolatedAsyncioTestCase):
    async def test_quiescent_activation_restart_and_interlock(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            legacy=root/".storage"/"climatecentral_scheduler.climate_lyfco_12k_duo.json"
            legacy.parent.mkdir()
            now=time.time()
            data={"timer":{"id":"a","at":now-1,"command":{"mode":"off"}},
                  "rules":[{"id":"r","enabled":True,"days":[0,1,2,3,4,5,6],"time":"07:00",
                            "created":0,"last_day":"2026-12-01","command":{"mode":"heat"}}],
                  "schedule_enabled":True,"last":None,"history":[]}
            original=json.dumps({"version":1,"data":data})
            legacy.write_text(original)
            generation=stage(root,"entry",ENTITY,False)["generation"]
            async def executor(func,*args): return func(*args)
            hass=NS(config=NS(components={"climatecentral_scheduler"},time_zone="Europe/Stockholm",path=lambda *x:str(root.joinpath(*x))),
                    data={},services=NS(has_service=lambda *x:False,async_call=AsyncMock()),async_add_executor_job=executor)
            entry=NS(entry_id="entry",data={"entity":ENTITY,"fault_entity":"binary_sensor.fault"})
            scheduler=ns.NativeScheduler(hass,entry,lambda x:None)
            await scheduler.load()
            scheduler.running=True
            with self.assertRaises(Exception): await scheduler.activate(generation)
            hass.config.components.clear()
            legacy.write_text(original+" ")
            with self.assertRaises(ValueError): await scheduler.activate(generation)
            legacy.write_text(original)
            await scheduler.activate(generation)
            self.assertTrue(scheduler.can_run())
            self.assertIsNone(scheduler.data["timer"])
            self.assertEqual(scheduler.data["last"]["status"],"expired")
            self.assertEqual(scheduler.data["rules"][0]["last_day"],"2026-12-01")
            self.assertEqual(legacy.read_text(),original)
            await scheduler.close()
            restarted=ns.NativeScheduler(hass,entry,lambda x:None)
            await restarted.load()
            restarted.running=True
            await restarted.resume()
            self.assertTrue(restarted.can_run())
            # Simulate confirmed stop; reserve before command and never replay.
            hass.states={ENTITY:NS(state="heat",attributes={"hvac_modes":["heat","off"]})}
            async def apply(domain,service,data,blocking):
                persisted=ns.persistence.load(restarted.path)
                self.assertEqual(persisted["last"]["status"],"reserved")
                self.assertIsNone(persisted["timer"])
                hass.states[ENTITY].state=data["hvac_mode"]
            hass.services.async_call.side_effect=apply
            updated=dict(restarted.data,timer={"id":"stop","at":time.time()-1,"command":{"mode":"off"}})
            await restarted.commit(updated)
            await restarted.tick()
            self.assertEqual(restarted.data["last"]["status"],"confirmed")
            await restarted.tick()
            hass.services.async_call.assert_awaited_once()
            hass.services.async_call.reset_mock()
            hass.config.components.add("climatecentral_scheduler")
            await restarted.tick()
            self.assertFalse(restarted.can_run())
            hass.services.async_call.assert_not_called()
            await restarted.deactivate()
            self.assertFalse(restarted.data["enabled"])
            self.assertEqual(legacy.read_text(),original)

    def test_reserved_and_future_deadline_preserved(self):
        now=time.time()
        data={"timer":{"id":"future","at":now+30,"command":{"mode":"off"}},
              "rules":[],"last":{"status":"reserved","id":"a"},"history":[]}
        result=ns.skip_past(data,now)
        self.assertEqual(result["last"]["status"],"unconfirmed")
        self.assertEqual(result["timer"],data["timer"])
        self.assertEqual(data["last"]["status"],"reserved")
