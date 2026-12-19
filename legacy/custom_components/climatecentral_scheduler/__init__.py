"""Local, durable timer and scheduler for one configured climate entity."""
import asyncio
from copy import deepcopy
from datetime import timedelta
import logging
import time
from uuid import uuid4
from zoneinfo import ZoneInfo
import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from . import persistence
from homeassistant.helpers.service import async_register_admin_service
from .engine import command, rule_fields, due_rules, next_rule, choose, timer_due, MODES

DOMAIN='climatecentral_scheduler'
STATE='sensor.climatecentral_lyfco_scheduler'
_LOG=logging.getLogger(__name__)
CONFIG_SCHEMA=vol.Schema({DOMAIN:vol.Schema({
    vol.Required('entity'):cv.entity_id, vol.Required('fault_entity'):cv.entity_id,
    vol.Optional('main_power_entity'):cv.entity_id,
    vol.Optional('allowed_fan_modes',default=['low','high']):[cv.string],
    vol.Optional('missed_schedule_seconds',default=60):vol.All(vol.Coerce(int),vol.Range(min=10,max=300)),
    vol.Optional('missed_start_seconds',default=60):vol.All(vol.Coerce(int),vol.Range(min=0,max=300)),
    vol.Optional('missed_stop_seconds',default=300):vol.All(vol.Coerce(int),vol.Range(min=0,max=3600)),
})},extra=vol.ALLOW_EXTRA)
CMD={vol.Required('mode'):vol.In(MODES),vol.Optional('temperature'):vol.Coerce(float),vol.Optional('fan'):cv.string,vol.Optional('preset'):cv.string}
SCHEMAS={
    'set_timer':vol.Schema({**CMD,vol.Required('minutes'):vol.All(vol.Coerce(int),vol.Range(min=1,max=1440))}),
    'cancel_timer':vol.Schema({}),
    'save_rule':vol.Schema({**CMD,vol.Optional('id'):cv.string,vol.Required('time'):cv.string,vol.Required('days'):[vol.All(vol.Coerce(int),vol.Range(min=0,max=6))],vol.Optional('enabled',default=True):cv.boolean}),
    'delete_rule':vol.Schema({vol.Required('id'):cv.string}),
    'enable_rule':vol.Schema({vol.Required('id'):cv.string,vol.Required('enabled'):cv.boolean}),
    'set_schedule_enabled':vol.Schema({vol.Required('enabled'):cv.boolean}),
}

class Scheduler:
    def __init__(self,hass,cfg):
        self.hass=hass; self.cfg=cfg; self.entity=cfg['entity']; self.tz=ZoneInfo(hass.config.time_zone)
        self.path=hass.config.path('.storage',DOMAIN+'.'+self.entity.replace('.','_')+'.json')
        self.data={'timer':None,'rules':[],'schedule_enabled':True,'last':None,'history':[]}
        self.lock=asyncio.Lock(); self.ready=False; self.busy=False

    async def load(self):
        raw=await self.hass.async_add_executor_job(persistence.load,self.path)
        if raw is not None:
            if not isinstance(raw,dict) or not isinstance(raw.get('rules'),list) or 'timer' not in raw or 'schedule_enabled' not in raw:
                raise HomeAssistantError('Invalid scheduler storage; not overwritten')
            # Validate storage shape before allowing any commands.
            for r in raw['rules']:
                rule_fields(r['time'],r['days'],r['enabled']); self.parse_command(r['command']); float(r['created']); str(r['id'])
            if raw['timer']:
                self.parse_command(raw['timer']['command']); float(raw['timer']['at']); str(raw['timer']['id'])
            self.data.update(raw)
        # A previous execution was reserved before a crash; never replay blindly.
        if self.data.get('last') and self.data['last'].get('status')=='reserved':
            await self.finish(self.data['last'],'unconfirmed','Interrupted by HA restart; no retry')
        self.publish()

    @staticmethod
    def parse_command(d):
        return command(d['mode'],d.get('temperature'),d.get('fan'),d.get('preset'))

    async def commit(self,data):
        try:
            await self.hass.async_add_executor_job(persistence.save,self.path,data)
        except Exception as err:
            self.ready=False;self.publish()
            raise HomeAssistantError('Scheduler storage write failed; scheduling disabled until restart') from err
        self.data=data

    def publish(self):
        now=time.time(); timer=self.data['timer']; rules=self.data['rules']; enabled=self.data['schedule_enabled']
        attrs={'friendly_name':'ClimateCentral Lyfco Scheduler','icon':'mdi:calendar-clock','target':self.entity,'ready':self.ready,'busy':self.busy,'timer':timer,'remaining':max(0,int(timer['at']-now)) if timer else 0,'rules':rules,'schedule_enabled':enabled,'next':next_rule(rules,now,self.tz) if enabled else None,'last':self.data.get('last'),'history':self.data.get('history',[])[-10:], 'time_zone':str(self.tz)}
        self.hass.states.async_set(STATE,'ready' if self.ready else 'starting',attrs)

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
        if not self.ready: raise HomeAssistantError('Scheduler not ready')
        d=call.data; name=call.service
        async with self.lock:
            if not self.ready: raise HomeAssistantError('Scheduler not ready')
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
        if not self.ready: raise HomeAssistantError('HA stopping or scheduler disabled')
        self.check_capabilities(cmd,True)
        async def change(service,key,value,match):
            if not self.ready: raise HomeAssistantError('HA stopping or scheduler disabled')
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
        if not self.ready or self.lock.locked(): return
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

async def async_setup(hass:HomeAssistant,config):
    cfg=config[DOMAIN]
    if not cfg['entity'].startswith('climate.') or not cfg['fault_entity'].startswith('binary_sensor.'):
        raise HomeAssistantError('Scheduler needs climate and binary_sensor fault entities')
    scheduler=Scheduler(hass,cfg);await scheduler.load();hass.data[DOMAIN]=scheduler
    for name,schema in SCHEMAS.items():
        async_register_admin_service(hass,DOMAIN,name,scheduler.service,schema=schema)
    async def started(_hass):
        scheduler.ready=True;scheduler.publish()
        cancel=async_track_time_interval(hass,scheduler.tick,timedelta(seconds=10))
        async def stopping(_event):
            scheduler.ready=False;cancel()
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP,stopping)
    async_at_started(hass,started)
    return True
