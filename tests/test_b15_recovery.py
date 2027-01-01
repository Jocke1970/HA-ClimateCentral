"""Simulated recovery lifecycle; never uses a real switch."""
import asyncio
import datetime as dt
import unittest
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo
from custom_components.climatecentral.recovery import RecoveryMonitor

class MemoryStore:
    def __init__(self): self.saved = None
    async def async_save(self, data):
        import copy
        self.saved = copy.deepcopy(data)
    async def async_load(self): return self.saved

class RecoveryTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = dt.datetime(2026,12,27,12,tzinfo=dt.timezone.utc)
        self.states, self.calls = {}, []
        self.entry = NS(entry_id="test", data={"entity":"climate.ac","fault_entity":"binary_sensor.fault","main_power_entity":"switch.mains","power_entity":"sensor.power"},options={"recovery_enabled":True,"recovery_hardware_verified":True,"notify_enabled":True})
        async def service(domain, name, data, **kw):
            self.calls.append((domain,name,data))
        self.hass = NS(states=self.states,services=NS(async_call=service,has_service=lambda *a:True))
        self.monitor = RecoveryMonitor.__new__(RecoveryMonitor)
        self.monitor.hass,self.monitor.entry,self.monitor.store=self.hass,self.entry,MemoryStore()
        self.monitor.data={"phase":"idle","attempts":[],"incidents":[],"reason":None}
        self.monitor.safe=True
        self.monitor.lock=asyncio.Lock()
        self.monitor.last=self.monitor.idle_since=self.monitor.lost_since=None
        self.monitor.last_mode=None
        self.monitor.last_clear=self.monitor.attempted=False
        self.monitor.previous_active=None
        self.set("climate.ac","heat")
        self.set("binary_sensor.fault","off",fault_code=0)
        self.set("switch.mains","on")
        self.set("sensor.power","8",unit_of_measurement="W")
    def set(self, entity, state, **attrs):
        prior=self.states.get(entity)
        self.states[entity]=NS(state=state,attributes=attrs,last_reported=self.now,last_changed=prior.last_changed if prior and prior.state==state else self.now)
    async def step(self, secs=60, watts=8, blocked=False):
        self.now+=dt.timedelta(seconds=secs)
        if watts is not None: self.set("sensor.power",str(watts),unit_of_measurement="W")
        return await self.monitor.sample(self.now,ZoneInfo("Europe/Stockholm"),True,blocked)
    async def outage(self, watts=8, blocked=False):
        await self.step(watts=watts)
        self.set("climate.ac","unavailable")
        for _ in range(6): result=await self.step(watts=watts,blocked=blocked)
        return result
    def commands(self): return [c[1] for c in self.calls if c[0]=="switch"]
    async def test_complete_recovery(self):
        result=await self.outage()
        self.assertEqual(result["phase"],"await_off")
        self.assertEqual(self.commands(),["turn_off"])
        self.set("switch.mains","off")
        for _ in range(4): result=await self.step(watts=0)
        self.assertEqual(result["phase"],"await_on")
        self.assertEqual(self.commands(),["turn_off","turn_on"])
        self.set("switch.mains","on")
        await self.step()
        self.set("climate.ac","heat")
        self.assertEqual((await self.step())["phase"],"done")
        self.assertEqual(self.commands(),["turn_off","turn_on"])
    async def test_active_stale_and_scheduler(self):
        self.assertEqual((await self.outage(watts=850))["reason"],"waiting_for_fresh_standby")
        for _ in range(5): await self.step(watts=None)
        self.assertEqual(self.commands(),[])
        for _ in range(6): await self.step(blocked=True)
        self.assertEqual(self.commands(),[])
    async def test_manual_off_and_switch_unavailable(self):
        self.set("switch.mains","unavailable")
        self.assertEqual((await self.outage())["reason"],"switch_unavailable_or_off")
        self.assertEqual(self.commands(),[])
        self.set("switch.mains","off")
        await self.step()
        self.assertEqual(self.commands(),[])
    async def test_restart_after_off_never_reenergizes(self):
        await self.outage()
        self.set("switch.mains","off")
        await self.step(watts=0)
        await self.monitor.load()
        self.assertEqual(self.monitor.data["phase"],"failed")
        for _ in range(6): await self.step(watts=0)
        self.assertEqual(self.commands(),["turn_off"])
    async def test_notification_independent_deduplicated(self):
        self.entry.options["recovery_enabled"]=False
        self.set("binary_sensor.fault","on",fault_code=4)
        await self.step()
        await self.step()
        self.assertEqual(len([c for c in self.calls if c[0]=="persistent_notification"]),1)
        self.assertEqual(self.commands(),[])
        self.assertIn("FT",self.calls[0][2]["message"])
        self.set("binary_sensor.fault","off",fault_code=0)
        await self.step()
        self.assertEqual(self.monitor.data["incidents"],[])
    async def test_unknown_not_disconnect(self):
        await self.step()
        self.set("climate.ac","unknown")
        for _ in range(10): await self.step()
        self.assertEqual(self.commands(),[])
        self.assertEqual(self.monitor.data["incidents"],[])
    async def test_manual_override(self):
        await self.outage()
        self.set("switch.mains","off")
        await self.step(watts=0)
        self.set("switch.mains","on")
        self.assertEqual((await self.step())["phase"],"failed")
        self.assertEqual(self.commands(),["turn_off"])
    async def test_cooldown(self):
        self.monitor.data["attempts"]=[{"ts":self.now.timestamp(),"day":"2026-12-27"}]
        self.assertEqual((await self.outage())["reason"],"attempt_limit")
        self.assertEqual(self.commands(),[])
    async def test_history_delivery_and_resolution(self):
        self.entry.options.update(recovery_enabled=False,notify_service="notify.mobile_test",notify_language="sv",notify_resolved=True)
        self.set("binary_sensor.fault","on",fault_code=4)
        result=await self.step()
        self.assertEqual(result["notification_history"][0]["kind"],"opened")
        self.assertEqual(result["last_delivery"]["delivery"],{"persistent":"accepted","notify":"accepted"})
        self.assertIn("full vattentank",self.calls[-1][2]["message"])
        self.set("climate.ac","unavailable")
        result=await self.step()
        self.assertIn("device_fault_4",result["incidents"])
        self.assertEqual(len(result["notification_history"]),1)
        await self.monitor.load()
        self.set("climate.ac","heat")
        self.set("binary_sensor.fault","off",fault_code=0)
        result=await self.step()
        self.assertEqual(result["notification_history"][-1]["kind"],"resolved")
        self.assertIn("Åtgärdat",self.calls[-1][2]["message"])
        self.assertEqual(self.commands(),[])
    async def test_test_isolated_and_throttled(self):
        self.entry.options.update(notify_service="notify.mobile_test")
        old=dict(self.monitor.data)
        event=await self.monitor.test_notification()
        self.assertEqual(event["delivery"]["notify"],"accepted")
        self.assertEqual(self.monitor.data["incidents"],old["incidents"])
        self.assertEqual(self.monitor.data["phase"],old["phase"])
        self.assertEqual(self.commands(),[])
        with self.assertRaises(ValueError):
            await self.monitor.test_notification()
        await self.monitor.load()
        with self.assertRaises(ValueError):
            await self.monitor.test_notification()
    async def test_missing_and_failed_service(self):
        self.entry.options.update(notify_service="notify.missing")
        self.hass.services.has_service=lambda *a:False
        event=await self.monitor.test_notification()
        self.assertEqual(event["delivery"]["notify"],"unavailable")
        self.assertEqual(event["delivery"]["persistent"],"accepted")
        self.monitor.data["last_test"]["ts"]=0
        self.hass.services.has_service=lambda *a:True
        async def fail(domain,*a,**kw):
            if domain=="notify": raise RuntimeError("offline")
        self.hass.services.async_call=fail
        with self.assertLogs("custom_components.climatecentral.recovery",level="WARNING"):
            event=await self.monitor.test_notification()
        self.assertEqual(event["delivery"]["notify"],"failed")
        self.assertEqual(self.commands(),[])
    async def test_restart_pending_never_replayed(self):
        cfg={"service":"notify.mobile_test"}
        event=self.monitor._event("connection_lost","opened",cfg,True)
        self.monitor.data.update(incidents=["connection_lost"],notification_history=[event])
        await self.monitor.save()
        await self.monitor.load()
        self.assertEqual(self.monitor.data["notification_history"][0]["delivery"]["notify"],"unknown_after_restart")
        self.assertEqual(self.calls,[])
