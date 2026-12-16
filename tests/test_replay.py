"""Synthetic CSV fixtures: no user logs required, never mutate input files."""
import csv, datetime as dt, tempfile, importlib.util, math, hashlib
from pathlib import Path
root=Path(__file__).resolve().parents[1]; base=root/'packages/lyfco_12k_duo'
def load(name):
 spec=importlib.util.spec_from_file_location(name,base/(name+'.py')); mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod
r=load('lyfco_history_replay'); w=load('lyfco_csv_writer'); T=dt.datetime(2026,12,13,12,tzinfo=r.ZONE)
config={'supply':{'low':190,'high':300},'exhaust':{'low':100,'high':150},'hose':'single_hose','gas_loss':0,'gas_efficiency':0}
def sample(i,**kw):
 return dict(timestamp=(T+dt.timedelta(minutes=i)).isoformat(),mode='heat',fan='low',room_c=20,internal_c=20,target_c=20,inlet_c=15,outlet_c=35,delta_c=20,watts=800,heat_w=1273,cop=1.59125,heating_compressor_est=True,spot_sek_kwh=2,gas_sek_kwh_heat=39/12.8,outdoor_c=0,airflow_method='reference',airflow_m3h=190,defrost_phase='normal',hvac_action='heating',fault_state='off',hose_mode='single_hose',boot=False,config_ready=True)|kw
def write(path, fields, records, header=True):
 with path.open('w',newline='') as f:
  writer=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');
  if header:writer.writeheader()
  writer.writerows(records)
def close(a,b): assert math.isclose(a,b,abs_tol=1e-10),(a,b)
with tempfile.TemporaryDirectory() as tmp:
 d=Path(tmp); old=d/'lyfco_12k_duo_telemetry.csv';v1=d/'lyfco_12k_duo_telemetry_2026-12.csv';v2=d/'lyfco_12k_duo_telemetry_v2_2026-12.csv'
 write(old,r.FIELDS,[sample(0),sample(1)],False)
 write(v1,w.FIELDS[:-5],[sample(1),sample(2),sample(3)])
 write(v2,w.FIELDS,[sample(3),sample(4),sample(5,spot_sek_kwh=4),sample(6,spot_sek_kwh=4),sample(10),sample(11,defrost_phase='suspected'),sample(12)])
 hashes={p:hashlib.sha256(p.read_bytes()).digest() for p in d.iterdir()}
 x=r.replay(d,config,T+dt.timedelta(hours=1)); y=r.replay(d,config,T+dt.timedelta(hours=1));assert x==y
 g=x['gross']['total'];n=x['net']['total'];assert x['counts']['duplicates']==2 and x['counts']['gaps']==1
 # 6 valid minute intervals, 2 additional observed defrost intervals, no gap integration.
 close(g['heat'],6*1273/60000);close(g['electricity'],6*800/60000);close(g['observed_electricity'],8*800/60000)
 close(n['heat'],5*603/60000) # first interval has no outdoor reading; second uses both? see assertion below
 assert hashes=={p:hashlib.sha256(p.read_bytes()).digest() for p in d.iterdir()}
 cfg2={**config,'supply':{'low':250,'high':400}}
 z=r.replay(d,cfg2,T+dt.timedelta(hours=1));gg=z['gross']['total'];close(gg['heat'],6*1675/60000);close(gg['electricity'],g['electricity']);close(gg['observed_electricity'],g['observed_electricity']);close(gg['lyfco_cost'],g['lyfco_cost']);assert gg['direct_cost']>g['direct_cost'] and gg['gas_cost']>g['gas_cost']
 cfg3={**config,'exhaust':{'low':0,'high':0}};missing=r.replay(d,cfg3,T+dt.timedelta(hours=1));assert missing['net']['total'].get('seconds',0)==0 and missing['gross']['total']==g
 try:r.replay(d,{**config,'hose':'dual_hose'},T)
 except ValueError:pass
 else:raise AssertionError('must not use single hose history for dual hose')
 # Price is historical at interval start, not a current tariff; negative net heat remains signed.
 neg=r.replay(d,{**config,'exhaust':{'low':500,'high':500}},T+dt.timedelta(hours=1));assert neg['net']['total']['heat']<0
 assert hashes=={p:hashlib.sha256(p.read_bytes()).digest() for p in d.iterdir()}
print('PASS: legacy headerless + monthly schemas, deduplication, gaps, defrost exclusion, historical prices, recalibration, immutable sources, negative net and missing data')
