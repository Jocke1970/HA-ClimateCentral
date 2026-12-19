"""Append one validated sample to the local monthly log, no network or device writes."""
import base64
import csv
import datetime as dt
import json
from pathlib import Path
import sys
import fcntl

FIELDS = ['timestamp','mode','fan','room_c','internal_c','target_c','inlet_c','outlet_c','delta_c','watts','heat_w','cop','heating_compressor_est','spot_sek_kwh','gas_sek_kwh_heat','internal_minus_room_c','internal_minus_inlet_c','outdoor_c','airflow_method','airflow_m3h','defrost_phase','filter_hours','hvac_action','fault_state','hose_mode','boot','config_ready']
KEYS = ['mode','fan','room','internal','target','inlet','outlet','delta','watts','heat','cop','active','price','gas']

def append(payload, directory):
    if len(payload)>16000:
        raise ValueError('oversized sample')
    data=json.loads(base64.b64decode(payload,validate=True))
    timestamp=dt.datetime.fromisoformat(data['timestamp'])
    if timestamp.tzinfo is None:
        raise ValueError('timestamp must have timezone')
    s=data['sample']
    def diff(a,b):
        x,y=s.get(a),s.get(b)
        return x-y if isinstance(x,(int,float)) and isinstance(y,(int,float)) else None
    row=[timestamp.isoformat(),*[s.get(k) for k in KEYS],diff('internal','room'),diff('internal','inlet'),s.get('outdoor'),s.get('model'),s.get('flows',{}).get(s.get('fan')),data.get('defrost'),data.get('filter_hours'),s.get('action'),s.get('fault'),s.get('hose'),s.get('boot'),s.get('config_ready')]
    path=Path(directory)/f'lyfco_12k_duo_telemetry_v2_{timestamp:%Y-%m}.csv'
    with path.open('a+',newline='',encoding='utf-8') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        f.seek(0)
        existing=next(csv.reader(f),None)
        if existing is not None and existing!=FIELDS:
            raise ValueError('unexpected CSV header; existing file preserved')
        f.seek(0,2)
        writer=csv.writer(f)
        if existing is None: writer.writerow(FIELDS)
        writer.writerow(row)
        f.flush()
    return path

if __name__=='__main__':
    append(sys.argv[1],Path(__file__).resolve().parent)
