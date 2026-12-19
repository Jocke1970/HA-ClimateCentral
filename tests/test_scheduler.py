"""Pure engine, real file persistence, and isolated mock HA service adapter tests.
Not a Home Assistant Core integration test; HA imports/schema are stubbed here.
"""
from pathlib import Path
import sys, types, importlib, importlib.util, asyncio, tempfile, copy
from datetime import datetime
from zoneinfo import ZoneInfo
from types import SimpleNamespace as NS
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
# Import actual package under mock HA/voluptuous modules when Core isn't installed.
def module(name,**kw):
    m=types.ModuleType(name);m.__dict__.update(kw);sys.modules[name]=m;return m
vol=module('voluptuous',Schema=lambda x,**kw:x,Required=lambda x,**kw:x,Optional=lambda x,**kw:x,All=lambda *x:x,Coerce=lambda x:x,Range=lambda **kw:kw,In=lambda x:x,ALLOW_EXTRA=True)
module('homeassistant');module('homeassistant.core',HomeAssistant=object,ServiceCall=object)
module('homeassistant.exceptions',HomeAssistantError=RuntimeError)
cv=module('homeassistant.helpers.config_validation',entity_id=str,string=str,boolean=bool)
module('homeassistant.helpers',config_validation=cv)
module('homeassistant.helpers.event',async_track_time_interval=lambda *args:lambda:None)
module('homeassistant.helpers.start',async_at_started=lambda *args:None)
module('homeassistant.helpers.service',async_register_admin_service=lambda *a,**kw:None)
module('homeassistant.const',EVENT_HOMEASSISTANT_STOP='stop')
sys.path.insert(0,str(ROOT/'legacy/custom_components'))
import climatecentral_scheduler as integration
from climatecentral_scheduler.engine import command,rule_fields,slot,due_rules,next_rule,choose,timer_due
from climatecentral_scheduler import persistence
TZ=ZoneInfo('Europe/Stockholm')
def ts(y,m,d,h,mi,s=0,fold=0):return datetime(y,m,d,h,mi,s,tzinfo=TZ,fold=fold).timestamp()
def rule(id='r',mode='heat',time='07:00',days=[0,1,2,3,4,5,6]):return {**rule_fields(time,days),'id':id,'command':command(mode),'created':0,'last_day':''}
r=rule(); now=ts(2026,12,14,7,0,10)
assert len(due_rules([r],now,TZ))==1 and not due_rules([r],now+70,TZ)
r['last_day']='2026-12-14'; assert not due_rules([r],now,TZ);assert next_rule([r],now,TZ)['at']==ts(2026,12,15,7,0)
r=rule(time='02:30'); assert slot(datetime(2026,3,29).date(),r,TZ) is None
assert len(due_rules([r],ts(2026,10,25,2,30,10,0),TZ))==1 and not due_rules([r],ts(2026,10,25,2,30,10,1),TZ)
r=rule(time='23:59'); assert len(due_rules([r],ts(2026,12,15,0,0,0),TZ))==1
r['created']=ts(2026,12,14,23,59,15);assert not due_rules([r],ts(2026,12,14,23,59,30),TZ)
assert choose([{'source':'timer','id':'a','at':now,'command':command('heat')},{'source':'schedule','id':'b','at':now,'command':command('off')}])['id']=='b'
assert timer_due({'at':now-301,'command':command('off')},now,60,300)=='expired'
assert timer_due({'at':now-200,'command':command('off')},now,60,300)=='due'
assert timer_due({'at':now-61,'command':command('heat')},now,60,300)=='expired'
for args in [('off',20),('cool',float('nan')),('invalid',None)]:
    try: command(*args)
    except ValueError: pass
    else: raise AssertionError(args)
print('PASS: due windows, weekly weekdays, next event, midnight, DST spring/fall, conflict priority, validation')
with tempfile.TemporaryDirectory() as td:
    path=Path(td)/'state.json'; assert persistence.load(path) is None
    persistence.save(path,{'timer':{'at':now}}); assert persistence.load(path)=={'timer':{'at':now}}
    old=path.read_bytes()
    try:persistence.save(path,{'bad':float('nan')})
    except ValueError:pass
    else:raise AssertionError('NaN stored')
    assert path.read_bytes()==old
    path.write_text('{bad json')
    try:persistence.load(path)
    except ValueError:pass
    else:raise AssertionError('corrupt accepted')
    assert path.read_text()=='{bad json'
print('PASS: atomic persistence, restart readback, bad data preserves prior file, corrupt source untouched')
class MockStates:
    def __init__(self):self.d={}
    def get(self,k):return self.d.get(k)
    def async_set(self,k,state,attributes):self.d[k]=NS(state=state,attributes=copy.deepcopy(attributes))
class MockHA:
    def __init__(self,td):
        self.config=NS(time_zone='Europe/Stockholm',path=lambda *p:str(Path(td).joinpath(*p)))
        self.states=MockStates();self.calls=[];self.services=NS(async_call=self.call)
        self.states.async_set('climate.test','off',{'hvac_modes':['off','heat','cool'],'temperature':20,'min_temp':16,'max_temp':30,'target_temp_step':1,'supported_features':1,'fan_modes':['low','medium','high'],'fan_mode':'low','preset_modes':['sleep','comfort'],'preset_mode':'comfort'})
        self.states.async_set('binary_sensor.test_fault','off',{})
    async def async_add_executor_job(self,f,*args):return f(*args)
    async def call(self,domain,service,data,blocking):
        assert domain=='climate' and blocking and data['entity_id']=='climate.test';self.calls.append((service,data));s=self.states.get('climate.test')
        if service=='set_hvac_mode':s.state=data['hvac_mode']
        else:
            key=next(k for k in data if k!='entity_id');s.attributes[key]=data[key]
CFG={'entity':'climate.test','fault_entity':'binary_sensor.test_fault','allowed_fan_modes':['low','high'],'missed_schedule_seconds':60,'missed_start_seconds':60,'missed_stop_seconds':300}
async def scenario(td):
    h=MockHA(td);s=integration.Scheduler(h,CFG);await s.load();s.ready=True
    async def svc(name,**data):await s.service(NS(service=name,data=data))
    with patch.object(integration.time,'time',return_value=now-120):
        await svc('set_timer',mode='heat',minutes=1)
    # Restart restores a future timer; once due, it is consumed before climate call.
    s=integration.Scheduler(h,CFG);await s.load();s.ready=True
    with patch.object(integration.time,'time',return_value=now-55):await s.tick()
    assert s.data['timer'] is None and s.data['last']['status']=='confirmed' and len(h.calls)==1
    assert persistence.load(s.path)['timer'] is None
    with patch.object(integration.time,'time',return_value=now-50):await s.tick()
    assert len(h.calls)==1
    # Start blocked on active or missing fault; no retry when it clears.
    with patch.object(integration.time,'time',return_value=now):await svc('set_timer',mode='cool',minutes=1)
    h.states.async_set('binary_sensor.test_fault','on',{})
    with patch.object(integration.time,'time',return_value=now+61):await s.tick()
    assert s.data['last']['status']=='unconfirmed' and len(h.calls)==1
    h.states.async_set('binary_sensor.test_fault','off',{})
    with patch.object(integration.time,'time',return_value=now+62):await s.tick()
    assert len(h.calls)==1
    # Schedule applies target mode + temperature + fan + preset; second tick is idempotent.
    with patch.object(integration.time,'time',return_value=now-120):
        await svc('save_rule',mode='cool',temperature=22,fan='high',preset='sleep',time='07:00',days=[0],enabled=True)
    rid=s.data['rules'][0]['id']
    with patch.object(integration.time,'time',return_value=now):await s.tick()
    assert [x[0] for x in h.calls[1:]]==['set_hvac_mode','set_temperature','set_fan_mode','set_preset_mode']
    assert s.data['last']['status']=='confirmed' and s.data['rules'][0]['last_day']=='2026-12-14'
    with patch.object(integration.time,'time',return_value=now+10):await s.tick()
    assert len(h.calls)==5
    await svc('enable_rule',id=rid,enabled=False);assert not s.data['rules'][0]['enabled']
    await svc('delete_rule',id=rid);assert not s.data['rules']
    try:await svc('save_rule',mode='heat',fan='medium',time='07:00',days=[0],enabled=True)
    except RuntimeError:pass
    else:raise AssertionError('unsupported medium')
    # A storage write failure must not trigger device commands; scheduler disables.
    with patch.object(integration.time,'time',return_value=now):await svc('set_timer',mode='off',minutes=1)
    with patch.object(integration.time,'time',return_value=now+61),patch.object(persistence,'save',side_effect=OSError('disk full')):
        try:await s.tick()
        except RuntimeError:pass
        else:raise AssertionError('storage failure not raised')
    assert not s.ready and len(h.calls)==5
    # Crash reservation must not be replayed blindly.
    raw=persistence.load(s.path);raw['timer']=None;raw['last']={'source':'timer','id':'reserved','at':now,'command':command('off'),'status':'reserved'};persistence.save(s.path,raw)
    restart=integration.Scheduler(h,CFG);await restart.load();restart.ready=True;await restart.tick()
    assert restart.data['last']['status']=='unconfirmed' and len(h.calls)==5
with tempfile.TemporaryDirectory() as td:asyncio.run(scenario(td))
print('PASS: mock HA adapter, restart recovery, fault block/no retry, capability checks, weekly settings, pause/delete, storage failure, crash reservation')
