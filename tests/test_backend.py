import yaml,datetime,types,math
from pathlib import Path
from jinja2.nativetypes import NativeEnvironment
root=Path(__file__).resolve().parents[1]; base=root/'packages/lyfco_12k_duo'
for p in root.rglob('*.yaml'): yaml.safe_load(p.read_text())
perf=yaml.safe_load((base/'lyfco_12k_duo_performance.yaml').read_text())['template'][0]
cyc=yaml.safe_load((base/'lyfco_12k_duo_cycles.yaml').read_text())['template'][1]
# HA-like native Jinja rendering, not HA validation.
env=NativeEnvironment(trim_blocks=True,lstrip_blocks=True);env.filters['float']=lambda x,d=0: float(x) if x not in [None,'unknown','unavailable'] else d
now=datetime.datetime(2026,12,11,12,tzinfo=datetime.timezone.utc); clock=int(now.timestamp())
state={'input_select.climatecentral_lyfco_airflow_model':'assumed','climate.lyfco_12k_duo':'heat','sensor.lyfco_12k_duo_power':'800','sensor.lyfco_12k_insugsluft':'15','sensor.lyfco_12k_utblas':'35','sensor.tvoc_temperatur':'20','sensor.nordpool_kwh_se3_sek_2_10_025':'2','input_number.wecamp_gasolpris':'39','binary_sensor.climatecentral_lyfco_compressor':'on'}
attrs={'climate.lyfco_12k_duo':{'fan_mode':'low','current_temperature':20,'temperature':21,'temperature_unit':'°C'},'sensor.lyfco_12k_duo_power':{'unit_of_measurement':'W'},'sensor.nordpool_kwh_se3_sek_2_10_025':{'unit_of_measurement':'SEK/kWh'},'input_number.wecamp_gasolpris':{'unit_of_measurement':'kr/kg'}}
for id in ['sensor.lyfco_12k_insugsluft','sensor.lyfco_12k_utblas','sensor.tvoc_temperatur']:attrs[id]={'unit_of_measurement':'°C'}
env.globals.update(states=lambda k:state.get(k,'unknown'),state_attr=lambda k,a:attrs.get(k,{}).get(a),now=lambda:datetime.datetime.fromtimestamp(clock,datetime.timezone.utc),as_timestamp=lambda x:x.timestamp())
def run(block,kind,entity):
 ctx={'trigger':types.SimpleNamespace(platform=kind)}
 for action in block['actions']:
  for k,v in action['variables'].items():ctx[k]=env.from_string(v).render(**ctx)
  for k,x in list(ctx.items()):
   if isinstance(x,str) and x.strip().startswith('{'):
    import ast
    ctx[k]=ast.literal_eval(x.strip())
 attrs[entity]={'data':ctx['result']};return ctx['result']
P='sensor.climatecentral_lyfco_telemetry';C='sensor.climatecentral_lyfco_cycles'
# Seed old b6 totals: must survive, comparison starts empty.
old=run(perf,'homeassistant',P);old.pop('comparison');old['periods']['total']['heat']=6.57;old['periods']['total']['electricity']=4.02;old['periods']['total']['seconds']=10000
clock+=60; r=run(perf,'homeassistant',P);assert r['periods']['total']['heat']==6.57 and 'comparison' not in r and r['sample']['boot']
clock+=60;r=run(perf,'time_pattern',P);assert r['comparison']['periods']['total']['seconds']==0
clock+=60;r=run(perf,'time_pattern',P);c=r['comparison']['periods']['total'];h=1675/60000;e=800/60000
assert math.isclose(c['heat'],h) and math.isclose(c['electricity'],e) and math.isclose(c['gas_kg'],h/12.8) and math.isclose(c['gas_cost'],h/12.8*39+h/1.5*.0105*2) and math.isclose(c['lyfco_cost'],e*2) and c['active_seconds']==60
assert math.isclose(r['periods']['total']['heat'],6.57+h)
# Missing prices: no mixed price cohort. Prior sample price applies.
state['input_number.wecamp_gasolpris']='unavailable';clock+=60;r=run(perf,'time_pattern',P);b=r['comparison']['periods']['total'];clock+=60;r=run(perf,'time_pattern',P);c=r['comparison']['periods']['total'];assert c['seconds']==b['seconds'] and c['valid_seconds']==b['valid_seconds']+60
# Price recovery, idle consumes electricity; gaps do not count.
state['input_number.wecamp_gasolpris']='39';state['sensor.lyfco_12k_duo_power']='8';clock+=60;run(perf,'time_pattern',P);clock+=60;r=run(perf,'time_pattern',P);c=r['comparison']['periods']['total'];assert c['heat']==b['heat'] and c['electricity']>b['electricity']
clock+=300;r=run(perf,'time_pattern',P);assert r['comparison']['periods']['total']==c
# Cycle test: observed off, start 30 s later, 10 min run, stop at event, 2 min off.
state['binary_sensor.climatecentral_lyfco_compressor']='off';run(cyc,'homeassistant',C)
clock+=30;state['binary_sensor.climatecentral_lyfco_compressor']='on';state['sensor.lyfco_12k_duo_power']='800';run(perf,'time_pattern',P);r=run(cyc,'state',C);assert r['day']['starts']==1
for j in range(10):
 clock+=60;run(perf,'time_pattern',P);r=run(cyc,'time_pattern',C)
clock+=1;state['binary_sensor.climatecentral_lyfco_compressor']='off';state['sensor.lyfco_12k_duo_power']='8';r=run(cyc,'state',C);assert r['completed']['seconds']==601 and r['day']['count']==1 and r['day']['long']['count']==1 and math.isclose(r['completed']['cop'],1675/800)
for j in range(48):
 clock+=60;r=run(cyc,'time_pattern',C)
assert r['rolling']['3600']['duty'] is not None and r['rolling']['3600']['active']==601 and len(r['rows'])==3
# Restart does not fabricate transitions/cycles or count missing interval.
clock+=600;state['binary_sensor.climatecentral_lyfco_compressor']='on';r=run(cyc,'homeassistant',C);assert r['day']['starts']==1 and not r['cycle']
print('PASS: YAML parsing; same-model totals; comparison energy, prices, gas fan, missing prices, idle and gaps; cycle event timing, COP, rolling coverage, compressed history, restart.')

# Upgrade and model switch archive previous periods; no rolling values across models.
old=attrs[P]['data']; old.pop('model_key'); legacy=old['periods']['total']['heat']
clock+=60;r=run(perf,'homeassistant',P); assert r['archives'][-1]['periods']['total']['heat']==legacy and r['periods']['total']['heat']==0
clock+=60;r=run(perf,'time_pattern',P); assert r['sample']['model']=='assumed' and r['sample']['flows']=={'low':250,'high':400}
state['input_select.climatecentral_lyfco_airflow_model']='reference';clock+=60;r=run(perf,'time_pattern',P); assert r['sample']['flows']=={'low':190,'high':300} and len(r['archives'])==1 and r['periods']['total']['heat']==0 and not r['rows']
state['input_select.climatecentral_lyfco_airflow_model']='measured';clock+=60;r=run(perf,'time_pattern',P);assert r['sample']['cop'] is None and not r['sample']['calibrated']
state['input_select.climatecentral_lyfco_airflow_model']='assumed';attrs['climate.lyfco_12k_duo']['fan_mode']='medium';clock+=60;r=run(perf,'time_pattern',P);assert r['sample']['cop'] is None
attrs['climate.lyfco_12k_duo']['fan_mode']='low'
# Defrost simulation: normal, temperature drop, powered low-delta, two recovered samples.
D='sensor.climatecentral_lyfco_defrost'; block=yaml.safe_load((base/'lyfco_12k_duo_defrost.yaml').read_text())['template'][0]
state['sensor.lyfco_12k_duo_power']='800';attrs['climate.lyfco_12k_duo']['current_temperature']=20;state['sensor.lyfco_12k_utblas']='35';clock+=60;run(perf,'time_pattern',P);run(block,'state',D)
clock+=60;run(perf,'time_pattern',P);run(block,'state',D)
state['sensor.lyfco_12k_utblas']='22';attrs['climate.lyfco_12k_duo']['current_temperature']=14;state['sensor.lyfco_12k_duo_power']='550';clock+=60;run(perf,'time_pattern',P);r=run(block,'state',D);assert r['event']
clock+=60;run(perf,'time_pattern',P);run(block,'state',D)
state['sensor.lyfco_12k_utblas']='35';attrs['climate.lyfco_12k_duo']['current_temperature']=20;state['sensor.lyfco_12k_duo_power']='800'
for _ in range(2):
 clock+=60;run(perf,'time_pattern',P);r=run(block,'state',D)
assert r['total']==1 and r['last']['energy']>0 and not r['event']
# Filter: fan only counts, standby and restart gaps do not; explicit button clears counter.
F='sensor.climatecentral_lyfco_filter'; block=yaml.safe_load((base/'lyfco_12k_duo_maintenance.yaml').read_text())['template'][0]
state['climate.lyfco_12k_duo']='fan_only';state['sensor.lyfco_12k_duo_power']='124';clock+=15;run(block,'homeassistant',F);clock+=15;r=run(block,'time_pattern',F);assert r['seconds']==15
clock+=300;r=run(block,'homeassistant',F);assert r['seconds']==15
state['sensor.lyfco_12k_duo_power']='8';clock+=15;r=run(block,'time_pattern',F);assert r['seconds']==15
clock+=15;r=run(block,'state',F);assert r['seconds']==0
print('PASS: b8 migration archive, model switches, missing measured flows, unsupported medium, suspected defrost, filter runtime/reset.')
# b11: independent net history, signed loss, missing data, gas ventilation and measured warm flows.
N='sensor.climatecentral_lyfco_net'; netblock=yaml.safe_load((base/'lyfco_12k_duo_net.yaml').read_text())['template'][0]
prefix='input_number.climatecentral_lyfco_'
state.update({'climate.lyfco_12k_duo':'heat','sensor.lyfco_12k_duo_power':'800','sensor.lyfco_12k_utblas':'35','sensor.lyfco_12k_insugsluft':'15','sensor.tvoc_temperatur':'20','sensor.outdoor':'0','input_text.climatecentral_lyfco_outdoor_entity':'sensor.outdoor','input_select.climatecentral_lyfco_airflow_model':'reference','input_select.climatecentral_lyfco_hose_mode':'single_hose','binary_sensor.lyfco_12k_duo_problem':'off',prefix+'exhaust_low':'0',prefix+'exhaust_high':'0',prefix+'gas_vent_loss':'0',prefix+'gas_efficiency':'0'})
attrs['sensor.outdoor']={'unit_of_measurement':'°C'}
attrs['climate.lyfco_12k_duo']['fan_mode']='low'
def stepnet():
 global clock
 clock+=60;run(perf,'time_pattern',P);return run(netblock,'state',N)
r=stepnet();assert r['sample']['net'] is None and not r['sample']['configured']
state[prefix+'exhaust_low']='100';state[prefix+'exhaust_high']='150'
r=stepnet();assert r['sample']['configured'] and r['sample']['loss']==670 and r['sample']['gross']==1273 and r['sample']['net']==603
r=stepnet();q=r['periods']['total'];assert math.isclose(q['net'],603/60000) and math.isclose(q['gross'],1273/60000) and math.isclose(q['electricity'],800/60000)
assert math.isclose(q['direct_cost'],603/60000*2) and math.isclose(q['gas_kg'],603/60000/12.8)
# Missing outdoor sensor, negative net (not clipped), idle electricity.
state['sensor.outdoor']='unavailable';r=stepnet();assert r['sample']['net'] is None and r['periods']['total']['seconds']==60
state['sensor.outdoor']='-30';r=stepnet();assert r['sample']['net']<0
r=stepnet();assert r['periods']['total']['net']<q['net']
state['sensor.lyfco_12k_duo_power']='8';r=stepnet();assert r['sample']['loss']==0 and r['sample']['gross']==0
r=stepnet();assert r['periods']['total']['electricity']>q['electricity']
# Changing gas assumptions resets only net cohort and archives previous values.
oldgross=attrs[P]['data']['periods']['total']['heat'];state[prefix+'gas_vent_loss']='300';state[prefix+'gas_efficiency']='80';state['sensor.outdoor']='0';state['sensor.lyfco_12k_duo_power']='800';r=stepnet();assert r['gas_net_w']==1200 and r['periods']['total']['seconds']==0 and r['archives'][-1]['periods']['total']['seconds']>0 and attrs[P]['data']['periods']['total']['heat']>=oldgross
r=stepnet();q=r['periods']['total'];assert math.isclose(q['gas_hours'],q['net']/1.2) and math.isclose(q['gas_kg'],q['gas_hours']*1.5/.8/12.8)
# Missing prices do not erase physical heat, no fictitious matching.
state['input_number.wecamp_gasolpris']='unavailable';r=stepnet();q=r['periods']['total'];r=stepnet();assert r['periods']['total']['price_seconds']==q['price_seconds'] and r['periods']['total']['seconds']>q['seconds'];state['input_number.wecamp_gasolpris']='39'
# Balanced dual is explicitly a model, not measured exhaust; separate cohort.
state['input_select.climatecentral_lyfco_hose_mode']='dual_hose';r=stepnet();assert r['sample']['loss']==0 and r['sample']['net']==r['sample']['gross'] and r['periods']['total']['seconds']==0
# Fault at standby and gaps; measured model uses both helpers.
state['binary_sensor.lyfco_12k_duo_problem']='on';state['sensor.lyfco_12k_duo_power']='8';r=stepnet();assert r['sample']['gross']==0
state['binary_sensor.lyfco_12k_duo_problem']='off';state['sensor.lyfco_12k_duo_power']='800';state['input_select.climatecentral_lyfco_airflow_model']='measured';state[prefix+'supply_low']='210';state[prefix+'supply_high']='310';r=stepnet();assert attrs[P]['data']['sample']['calibrated'] and attrs[P]['data']['sample']['flows']=={'low':210,'high':310}
r=stepnet();q=r['periods']['total'];clock+=300;r=stepnet();assert r['periods']['total']==q
print('PASS: b11 warm/exhaust configuration, signed net heat, missing temperatures/prices, idle electricity, gas loss/efficiency, independent archive, dual hose, fault, gaps and measured flow helpers.')

# Transient unavailable helper on restart must not create spurious archive.
prev=attrs[N]['data']; state[prefix+'exhaust_low']='unavailable';r=stepnet();assert r['periods']==prev['periods'] and r['archives']==prev['archives'] and r['sample']['boot']
state[prefix+'exhaust_low']='100';prev=attrs[P]['data'];state[prefix+'supply_low']='unavailable';r=stepnet();assert attrs[P]['data']['model_key']==prev['model_key'] and not attrs[P]['data']['sample']['calibrated']
print('PASS: temporary helper unavailability preserves existing model history')

# b12: original comparison across model changes (no rewriting of archive segments).
from copy import deepcopy
state['input_select.climatecentral_lyfco_airflow_model']='reference'
state[prefix+'supply_low']='210'; state[prefix+'supply_high']='310'
state['input_select.climatecentral_lyfco_hose_mode']='single_hose'
state['sensor.lyfco_12k_duo_power']='800';state['input_number.wecamp_gasolpris']='39'
for _ in range(4): r=stepnet()
orig=deepcopy(attrs[P]['data']); assert orig['model_key']['name']=='reference'
expected=sum(a.get('comparison',{}).get('periods',{}).get('total',{}).get('heat',0) for a in orig['archives'])+orig['comparison']['periods']['total']['heat']
assert math.isclose(orig['combined_comparison']['periods']['total']['heat'],expected)
# startup with temporary valid but different selection -> wait for next stable read
state['input_select.climatecentral_lyfco_airflow_model']='assumed';clock+=60;r=run(perf,'homeassistant',P)
assert r['model_key']==orig['model_key'] and r['archives']==orig['archives'] and r['comparison']==orig['comparison']
clock+=60;r=run(perf,'time_pattern',P); assert r['model_key']==orig['model_key'] and r['sample']['boot']
state['input_select.climatecentral_lyfco_airflow_model']='reference';clock+=60;r=run(perf,'time_pattern',P)
assert r['archives']==orig['archives'] and r['comparison']==orig['comparison'] and r['combined_comparison']==orig['combined_comparison']
# actual switch: recorded totals preserved even though active segment starts anew
state['input_select.climatecentral_lyfco_airflow_model']='assumed';clock+=60;r=run(perf,'time_pattern',P)
assert len(r['archives'])==len(orig['archives'])+1 and r['archives'][-1]['comparison']==orig['comparison']
assert math.isclose(r['combined_comparison']['periods']['total']['heat'],expected)
state['input_select.climatecentral_lyfco_airflow_model']='reference';clock+=60;r=run(perf,'time_pattern',P)
assert math.isclose(r['combined_comparison']['periods']['total']['heat'],expected)
clock+=60;r=run(perf,'time_pattern',P)
assert math.isclose(r['combined_comparison']['periods']['total']['heat'],expected+1273/60000)
print('PASS: b12 restart transient model, preserved raw segments, aggregate all models once, model switch and return')
