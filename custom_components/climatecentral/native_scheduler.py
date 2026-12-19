"""Native timer/scheduler, activated only after explicit verified handover."""
import asyncio
from copy import deepcopy
import hashlib
import json
import logging
from pathlib import Path
import re
import time
from uuid import uuid4
from zoneinfo import ZoneInfo
from homeassistant.exceptions import HomeAssistantError
from . import scheduler_persistence as persistence
from .migration import validate_scheduler, _safe_existing
from .staging import _verify
from .schedule_engine import command, rule_fields, due_rules, next_rule, choose, timer_due, MODES

_LOG=logging.getLogger(__name__)


def import_scheduler(root, entry_id, entity, generation):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+",entry_id) or not re.fullmatch(r"[0-9a-f]{64}",generation):
        raise ValueError("Invalid generation")
    root=Path(root).resolve()
    directory=_safe_existing(root,root/".storage/climatecentral_migration"/entry_id/generation)
    manifest_path=_safe_existing(directory,directory/"manifest.json")
    payload=manifest_path.read_bytes()
    manifest=json.loads(payload)
    if hashlib.sha256(payload).hexdigest()!=generation or manifest.get("schema")!=1 or manifest.get("entity")!=entity:
        raise ValueError("Invalid migration identity")
    _verify(directory,manifest)
    relative=".storage/climatecentral_scheduler."+entity.replace(".","_")+".json"
    if relative not in manifest["files"]:
        raise ValueError("Generation does not contain a scheduler")
    staged=_safe_existing(directory,directory/relative).read_bytes()
    live=_safe_existing(root,root/relative).read_bytes()
    if live!=staged:
        raise ValueError("Legacy scheduler changed; stage again after disabling it")
    raw=json.loads(staged)
    if raw.get("version")!=1:
        raise ValueError("Unsupported scheduler storage")
    return validate_scheduler(raw["data"])


def skip_past(data,now):
    new=deepcopy(data)
    if new.get("last") and new["last"].get("status")=="reserved":
        record=dict(new["last"],status="unconfirmed",message="Interrupted; no retry",finished=now)
        new["last"]=record; new["history"]=(new.get("history",[])+[record])[-10:]
    timer=new.get("timer")
    if timer and timer["at"]<=now:
        record=dict(timer,source="timer",status="expired",message="Expired during handover or downtime",finished=now)
        new["timer"]=None; new["last"]=record; new["history"]=(new.get("history",[])+[record])[-10:]
    for rule in new["rules"]:
        rule["created"]=max(rule["created"],now)
    return new


class NativeScheduler:
    def __init__(self,hass,entry,notify):
        cfg=dict(entry.data, allowed_fan_modes=["low","high"], missed_schedule_seconds=60, missed_start_seconds=60, missed_stop_seconds=300)
        self.hass=hass; self.cfg=cfg; self.entity=cfg['entity']; self.tz=ZoneInfo(hass.config.time_zone)
        self.entry_id=entry.entry_id; self.notify=notify
        self.path=hass.config.path('.storage','climatecentral_native_scheduler.'+entry.entry_id+'.json')
        self.running=False; self.closed=False; self.cancel=[]; self.error=None
        self.data={'timer':None,'rules':[],'schedule_enabled':True,'last':None,'history':[], 'enabled':False, 'generation':None}
        self.lock=asyncio.Lock(); self.ready=False; self.busy=False

    async def load(self):
        try:
            raw=await self.hass.async_add_executor_job(persistence.load,self.path)
            if raw is not None:
                validate_scheduler(raw)
                if type(raw.get("enabled")) is not bool or not raw.get("generation"):
                    raise ValueError("Invalid native ownership record")
                self.data.update(raw)
        except (OSError,ValueError,TypeError,KeyError,OverflowError):
            self.error="invalid_storage"
            return

    def legacy_present(self):
        return ("climatecentral_scheduler" in self.hass.config.components
                or "climatecentral_scheduler" in self.hass.data
                or self.hass.services.has_service("climatecentral_scheduler","set_timer"))

    def can_run(self):
        return self.ready and self.running and not self.closed and not self.error and not self.legacy_present()

    async def resume(self):
        # No missed command may be replayed after a restart or ownership change.
        async with self.lock:
            if self.data["enabled"] and not self.error and self.legacy_present():
                new=deepcopy(self.data); new["enabled"]=False
                await self.commit(new)
            if not self.data["enabled"] or self.error or self.legacy_present() or not self.running or self.closed:
                self.ready=False; self.publish(); return
            new=skip_past(self.data,time.time())
            await self.commit(new)
            self.ready=True; self.publish()

    async def activate(self, generation):
        async with self.lock:
            if self.error or self.legacy_present() or not self.running or self.closed:
                raise HomeAssistantError("Legacy scheduler must be disabled and HA restarted before activation; check storage")
            if self.can_run():
                if generation and generation!=self.data["generation"]:
                    raise HomeAssistantError("Native scheduler already imported; cannot overwrite")
                return
            if self.data["generation"] is None:
                if not generation:
                    raise HomeAssistantError("A verified, quiescent scheduler generation is required")
                data=await self.hass.async_add_executor_job(import_scheduler,self.hass.config.path(),self.entry_id,self.entity,generation)
                data.update(enabled=True,generation=generation)
            else:
                if generation and generation!=self.data["generation"]:
                    raise HomeAssistantError("Native scheduler already imported; cannot overwrite")
                data=deepcopy(self.data); data["enabled"]=True
            if self.legacy_present():
                raise HomeAssistantError("Legacy scheduler active")
            await self.commit(skip_past(data,time.time()))
            self.ready=True; self.publish()

    async def deactivate(self):
        self.ready=False
        async with self.lock:
            if not self.error and self.data["generation"]:
                new=deepcopy(self.data); new["enabled"]=False
                await self.commit(new)
            self.publish()

    async def close(self):
        self.ready=False; self.closed=True; self.running=False
        for cancel in self.cancel:
            if cancel: cancel()
        self.cancel=[]
        async with self.lock:
            pass

    @staticmethod
    def parse_command(d):
        return command(d['mode'],d.get('temperature'),d.get('fan'),d.get('preset'))

    async def commit(self,data):
        try:
            await self.hass.async_add_executor_job(persistence.save,self.path,data)
        except Exception as err:
            self.ready=False;self.error="storage_write_failed";self.publish()
            raise HomeAssistantError('Scheduler storage write failed; scheduling disabled until restart') from err
        self.data=data

    def report(self):
        now=time.time(); timer=self.data["timer"]; rules=self.data["rules"]; enabled=self.data["schedule_enabled"]
        return {"target":self.entity,"owner":"native","ready":self.can_run(),"busy":self.busy,
                "enabled":self.data["enabled"],"generation":self.data["generation"],"error":self.error,
                "legacy_active":self.legacy_present(),"timer":timer,"remaining":max(0,int(timer["at"]-now)) if timer else 0,
                "rules":rules,"schedule_enabled":enabled,"next":next_rule(rules,now,self.tz) if enabled else None,
                "last":self.data.get("last"),"history":self.data.get("history",[])[-10:],"time_zone":str(self.tz)}

    def publish(self):
        self.notify(self.report())

    def check_capabilities(self,cmd, require_safe=False):
        s=self.hass.states.get(self.entity)
        if s is None or s.state in ('unknown','unavailable'): raise HomeAssistantError('Climate entity unavailable')
        a=s.attributes; mode=cmd['mode']
        if mode not in a.get('hvac_modes',[]): raise HomeAssistantError('Unsupported HVAC mode')
        if mode!='off' and require_safe:
            fault=self.hass.states.get(self.cfg['fault_entity'])
            if not fault or fault.state!='off': raise HomeAssistantError('Start blocked: fault active or unknown')
            if self.cfg.get('main_power_entity'):
                power=self.hass.states.get(self.cfg['main_power_entity'])
                if not power or power.state!='on': raise HomeAssistantError('Mains power not confirmed on')
        if 'temperature' in cmd:
            v=cmd['temperature']; step=float(a.get('target_temp_step') or 1); lo=a.get('min_temp'); hi=a.get('max_temp')
            if mode not in ('heat','cool','auto') or not (int(a.get('supported_features',0))&1) or lo is None or hi is None or not lo<=v<=hi or abs((v-lo)/step-round((v-lo)/step))>1e-5:
                raise HomeAssistantError('Unsupported target temperature or step')
        if 'fan' in cmd and (cmd['fan'] not in a.get('fan_modes',[]) or cmd['fan'] not in self.cfg['allowed_fan_modes']): raise HomeAssistantError('Unsupported fan mode')
        if 'preset' in cmd and cmd['preset'] not in a.get('preset_modes',[]): raise HomeAssistantError('Unsupported preset')
        return s

    async def service(self,call):
        if not self.can_run(): raise HomeAssistantError('Scheduler not ready')
        d=call.data; name=call.service
        async with self.lock:
            if not self.can_run(): raise HomeAssistantError('Scheduler not ready')
            new=deepcopy(self.data); now=time.time()
            try:
                if name in ('set_timer','save_rule'):
                    cmd=self.parse_command(d); self.check_capabilities(cmd)
                if name=='set_timer':
                    new['timer']={'id':uuid4().hex,'at':now+d['minutes']*60,'command':cmd}
                elif name=='cancel_timer': new['timer']=None
                elif name=='save_rule':
                    fields=rule_fields(d['time'],d['days'],d['enabled']); rid=d.get('id'); existing=next((r for r in new['rules'] if r['id']==rid),None)
                    if rid and not existing: raise ValueError('Rule not found')
                    if not existing and len(new['rules'])>=32: raise ValueError('Maximum 32 rules')
                    rule={**fields,'id':rid or uuid4().hex,'command':cmd,'created':now,'last_day':existing.get('last_day','') if existing and existing['time']==fields['time'] else ''}
                    new['rules']=[r for r in new['rules'] if r['id']!=rid]+[rule]
                elif name in ('delete_rule','enable_rule'):
                    r=next((r for r in new['rules'] if r['id']==d['id']),None)
                    if r is None: raise ValueError('Rule not found')
                    if name=='delete_rule': new['rules'].remove(r)
                    else: r.update(enabled=d['enabled'],created=now)
                elif name=='set_schedule_enabled':
                    new['schedule_enabled']=d['enabled']
                    if d['enabled']:
                        for r in new['rules']: r['created']=now
            except (ValueError,TypeError) as err: raise HomeAssistantError(str(err)) from err
            await self.commit(new); self.publish()

    async def apply(self,cmd):
        if not self.can_run(): raise HomeAssistantError('HA stopping or scheduler disabled')
        self.check_capabilities(cmd,True)
        async def change(service,key,value,match):
            if not self.can_run(): raise HomeAssistantError('HA stopping or scheduler disabled')
            self.check_capabilities(cmd,True)
            if match(): return
            await asyncio.wait_for(self.hass.services.async_call('climate',service,{'entity_id':self.entity,key:value},blocking=True),12)
            end=time.monotonic()+15
            while time.monotonic()<end:
                if match(): return
                await asyncio.sleep(.4)
            raise HomeAssistantError('No confirmation: '+key)
        def state(): return self.hass.states.get(self.entity)
        def attr(key,value):
            s=state(); return s is not None and s.state not in ('unknown','unavailable') and s.attributes.get(key)==value
        await change('set_hvac_mode','hvac_mode',cmd['mode'],lambda:state() is not None and state().state==cmd['mode'])
        for k,key in (('temperature','temperature'),('fan','fan_mode'),('preset','preset_mode')):
            if k in cmd:
                await change('set_'+key,key,cmd[k],lambda key=key,k=k:attr(key,cmd[k]))
        s=state()
        if s is None or s.state!=cmd['mode'] or any(not attr(key,cmd[k]) for k,key in (('temperature','temperature'),('fan','fan_mode'),('preset','preset_mode')) if k in cmd):
            raise HomeAssistantError('Final state differs from requested settings')

    async def finish(self,event,status,message):
        new=deepcopy(self.data); record={**event,'status':status,'message':message,'finished':time.time()}; new['last']=record
        new['history']=(new.get('history',[])+[record])[-10:]; await self.commit(new)

    async def tick(self,_=None):
        if not self.can_run() or self.lock.locked():
            if self.ready and self.legacy_present():
                await self.deactivate()
            return
        async with self.lock:
            now=time.time(); new=deepcopy(self.data); events=[]; timer=new['timer']; due=timer_due(timer,now,self.cfg['missed_start_seconds'],self.cfg['missed_stop_seconds'])
            if due:
                new['timer']=None
                if due=='due': events.append({**timer,'source':'timer'})
                else:
                    record={**timer,'source':'timer','status':'expired','message':'Outside recovery window','finished':now};new['last']=record;new['history']=(new.get('history',[])+[record])[-10:]
            if new['schedule_enabled']:
                for ts,r,key in due_rules(new['rules'],now,self.tz,self.cfg['missed_schedule_seconds']):
                    r['last_day']=key;events.append({'source':'schedule','id':r['id'],'at':ts,'command':r['command']})
            if not events:
                if due: await self.commit(new)
                self.publish();return
            winner=choose(events); losers=[{**e,'status':'skipped','message':'Conflicting event; stop/timer priority','finished':now} for e in events if e is not winner]
            new['history']=(new.get('history',[])+losers)[-10:]; new['last']={**winner,'status':'reserved'}
            # Persist consumed occurrence BEFORE issuing a device command.
            await self.commit(new); self.busy=True; self.publish()
            try:
                await self.apply(winner['command'])
            except Exception as err:
                _LOG.warning('ClimateCentral command not confirmed: %s',err)
                await self.finish(winner,'unconfirmed',str(err)[:200])
            else: await self.finish(winner,'confirmed','Reported state matches')
            finally: self.busy=False;self.publish()


async def install_scheduler(hass, entry, coordinator):
    """Register native actions and tick only after HA has started."""
    from datetime import timedelta
    import voluptuous as vol
    from homeassistant.helpers.service import async_register_admin_service
    from homeassistant.helpers.event import async_track_time_interval
    from homeassistant.helpers.start import async_at_started
    scheduler = NativeScheduler(hass, entry, coordinator.scheduler_changed)
    await scheduler.load()
    coordinator.scheduler = scheduler
    scheduler.publish()

    async def started(_hass):
        if scheduler.closed:
            return
        scheduler.running=True
        try:
            await scheduler.resume()
        except HomeAssistantError:
            _LOG.exception("Native scheduler startup failed")
        scheduler.cancel.append(async_track_time_interval(hass,scheduler.tick,timedelta(seconds=10)))

    async def stopping(_event):
        await scheduler.close()

    async def activate(call):
        if call.data.get("confirm") is not True:
            raise HomeAssistantError("Confirm exclusive scheduler handover")
        try:
            await scheduler.activate(call.data.get("generation"))
        except (OSError,ValueError,TypeError,KeyError) as err:
            raise HomeAssistantError(str(err)) from err

    async def deactivate(call):
        if call.data.get("confirm") is not True:
            raise HomeAssistantError("Confirm pausing the native scheduler")
        await scheduler.deactivate()

    cmd={vol.Required("mode"):vol.In(MODES),vol.Optional("temperature"):vol.Coerce(float),
         vol.Optional("fan"):str,vol.Optional("preset"):str}
    schemas={
        "set_timer":vol.Schema({**cmd,vol.Required("minutes"):vol.All(vol.Coerce(int),vol.Range(min=1,max=1440))}),
        "cancel_timer":vol.Schema({}),
        "save_rule":vol.Schema({**cmd,vol.Optional("id"):str,vol.Required("time"):str,
                              vol.Required("days"):[vol.All(vol.Coerce(int),vol.Range(min=0,max=6))],
                              vol.Optional("enabled",default=True):bool}),
        "delete_rule":vol.Schema({vol.Required("id"):str}),
        "enable_rule":vol.Schema({vol.Required("id"):str,vol.Required("enabled"):bool}),
        "set_schedule_enabled":vol.Schema({vol.Required("enabled"):bool}),
    }
    for name,schema in schemas.items():
        async_register_admin_service(hass,"climatecentral",name,scheduler.service,schema=schema)
    async_register_admin_service(hass,"climatecentral","activate_scheduler",activate,
                                 schema=vol.Schema({vol.Required("confirm"):bool,vol.Optional("generation"):str}))
    async_register_admin_service(hass,"climatecentral","deactivate_scheduler",deactivate,
                                 schema=vol.Schema({vol.Required("confirm"):bool}))
    scheduler.cancel.append(hass.bus.async_listen_once("homeassistant_stop",stopping))
    scheduler.cancel.append(async_at_started(hass,started))
    return scheduler


SCHEDULER_SERVICES=("set_timer","cancel_timer","save_rule","delete_rule","enable_rule",
                    "set_schedule_enabled","activate_scheduler","deactivate_scheduler")
