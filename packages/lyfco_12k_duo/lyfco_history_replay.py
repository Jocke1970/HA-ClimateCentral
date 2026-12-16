"""Read-only retrospective calculation, original single-hose configuration.
Minute samples are not a calibrated energy meter. Never modify source logs.
"""
import base64, csv, datetime as dt, json, math, sys, heapq, itertools
from pathlib import Path
from zoneinfo import ZoneInfo
from collections import defaultdict

ZONE=ZoneInfo('Europe/Stockholm')
FIELDS=['timestamp','mode','fan','room_c','internal_c','target_c','inlet_c','outlet_c','delta_c','watts','heat_w','cop','heating_compressor_est','spot_sek_kwh','gas_sek_kwh_heat','internal_minus_room_c','internal_minus_inlet_c']
MODES={'heat','cool','dry','fan_only','off','auto','heat_cool','unknown','unavailable'}
INVALID_ACTIONS={'idle','off','fan','defrost','defrosting','cooling','drying'}

def number(x):
    try:
        v=float(x)
        return v if math.isfinite(v) else None
    except (ValueError,TypeError): return None

def keys(t):
    return {'daily':t.strftime('%Y-%m-%d'),'weekly':t.strftime('%G-W%V'),'monthly':t.strftime('%Y-%m'),'total':'total'}

def parse(row, schema):
    t=dt.datetime.fromisoformat(row['timestamp'])
    if t.tzinfo is None or row.get('mode') not in MODES: raise ValueError('invalid timestamp/mode')
    inlet,outlet=number(row.get('inlet_c')),number(row.get('outlet_c'))
    return dict(t=t.timestamp(),mode=row.get('mode'),fan=row.get('fan'),w=number(row.get('watts')),delta=outlet-inlet if inlet is not None and outlet is not None else number(row.get('delta_c')),room=number(row.get('room_c')),outdoor=number(row.get('outdoor_c')),old_heat=number(row.get('heat_w')),price=number(row.get('spot_sek_kwh')),gas=number(row.get('gas_sek_kwh_heat')),defrost=row.get('defrost_phase'),action=row.get('hvac_action'),fault=row.get('fault_state'),hose=row.get('hose_mode'),boot=str(row.get('boot')).lower()=='true',schema=schema)

def rows(path, counts):
    with path.open(newline='',encoding='utf-8-sig') as f:
        reader=csv.reader(f); first=next(reader,None)
        if not first: return
        if set(FIELDS[:15]).issubset(first):
            header=first; schema=2 if {'hose_mode','fault_state','boot'}.issubset(header) else 1 if 'outdoor_c' in header else 0
        elif path.name=='lyfco_12k_duo_telemetry.csv' and len(first)==len(FIELDS):
            # b6/b7 emitted this exact order, usually without a header.
            header=FIELDS; schema=0; reader=itertools.chain([first],reader)
        else: counts['unsupported_files']+=1; return
        counts['files']+=1; prev=None
        for raw in reader:
            if len(raw)!=len(header): counts['invalid_rows']+=1; continue
            try: s=parse(dict(zip(header,raw)),schema)
            except (ValueError,TypeError,KeyError,OverflowError): counts['invalid_rows']+=1; continue
            if prev is not None and s['t']<prev: counts['out_of_order']+=1; continue
            prev=s['t']; yield s

def replay(directory, config, now=None):
    now=(now or dt.datetime.now(ZONE)).astimezone(ZONE)
    flows={k:number(config.get('supply',{}).get(k)) for k in ('low','high')}
    exhaust={k:number(config.get('exhaust',{}).get(k)) for k in ('low','high')}
    if not all(v is not None and 0<v<=1500 for v in flows.values()): raise ValueError('Both measured supply flows required')
    if config.get('hose')!='single_hose': raise ValueError('Historical replay is limited to the original single-hose configuration')
    net_configured=all(v is not None and 0<v<=1500 for v in exhaust.values())
    gas_loss=number(config.get('gas_loss')); efficiency=number(config.get('gas_efficiency'))
    if efficiency==0: efficiency=100
    gas_valid=gas_loss is not None and 0<=gas_loss<1500 and efficiency is not None and 0<efficiency<=100
    period_keys=keys(now)
    report={basis:{k:defaultdict(float,key=v) for k,v in period_keys.items()} for basis in ('gross','net')}
    counts=defaultdict(int); prev=None; start=None; end=None
    def heat(s):
        if s['w'] is None or s['w']<0 or s['mode']!='heat': return None
        if s['w']<25: return 0.
        if s['defrost']=='suspected' or s['action'] in {'defrost','defrosting'} or s['fault']=='on': return None
        if s['w']<300: return 0.  # same provisional compressor threshold as b11
        if s['delta'] is None or s['delta']<=0 or s['fan'] not in flows or s['action'] in INVALID_ACTIONS: return None
        if s['schema']<2 and (s['old_heat'] is None or s['old_heat']<=0): return None
        if s['schema']==2 and s['fault']!='off': return None
        return .335*flows[s['fan']]*s['delta']
    def loss(s):
        if not net_configured: return None
        if s['w'] is None or s['w']<0 or s['mode']!='heat': return None
        if s['w']<25: return 0.
        flow=exhaust.get(s['fan'])
        if flow is None or not 0<flow<=1500 or s['room'] is None or s['outdoor'] is None: return None
        return .335*flow*(s['room']-s['outdoor'])
    paths=sorted(Path(directory).glob('lyfco_12k_duo_telemetry_????-??.csv'))+sorted(Path(directory).glob('lyfco_12k_duo_telemetry_v2_????-??.csv'))
    legacy=Path(directory)/'lyfco_12k_duo_telemetry.csv'
    if legacy.exists(): paths.insert(0,legacy)
    merged=heapq.merge(*(rows(p,counts) for p in paths),key=lambda s:s['t'])
    # Merge monthly and legacy streams without loading all samples in RAM. Exact timestamp duplicates
    # count once. Prefer v2; conflicting same-schema rows are excluded, not averaged.
    for stamp,group in itertools.groupby(merged,key=lambda s:s['t']):
        batch=list(group); counts['duplicates']+=len(batch)-1
        newest=max(s['schema'] for s in batch); candidates=[s for s in batch if s['schema']==newest]; s=candidates[0]
        if any(other!=s for other in candidates[1:]): counts['conflicts']+=1; prev=None; continue
        if stamp>now.timestamp(): counts['future_rows']+=1; continue
        start=stamp if start is None else start; end=stamp; counts['rows']+=1
        a=prev; prev=s
        if a is None: continue
        sec=stamp-a['t']
        if not 0<sec<=90 or a['boot'] or s['boot']: counts['gaps']+=1; continue
        if a['mode']!='heat' or s['mode']!='heat': continue
        if any(x['schema']==2 and x['hose']!='single_hose' for x in (a,s)): counts['other_configuration']+=1; continue
        t=dt.datetime.fromtimestamp(a['t'],ZONE)
        # Do not silently attribute intervals spanning midnight to a wrong calendar period.
        if t.date()!=dt.datetime.fromtimestamp(stamp,ZONE).date(): counts['boundary_intervals']+=1; continue
        ek=(a['w']+s['w'])*sec/7200000 if all(x is not None and x>=0 for x in (a['w'],s['w'])) else None
        ha,hb=heat(a),heat(s); la,lb=loss(a),loss(s)
        gross=(ha+hb)*sec/7200000 if ha is not None and hb is not None and a['fan']==s['fan'] else None
        loss_k=(la+lb)*sec/7200000 if la is not None and lb is not None and a['fan']==s['fan'] else None
        active=sec*(int(a['w'] is not None and a['w']>=300)+int(s['w'] is not None and s['w']>=300))/2
        for basis,q in [('gross',gross),('net',gross-loss_k if gross is not None and loss_k is not None else None)]:
            for p,key in keys(t).items():
                if period_keys[p]!=key: continue
                d=report[basis][p]; d['observed_seconds']+=sec
                if ek is not None:
                    d['observed_electricity']+=ek
                    if a['price'] is not None: d['observed_cost']+=ek*a['price']; d['observed_price_seconds']+=sec
                if q is None or ek is None: continue
                d['seconds']+=sec; d['heat']+=q; d['electricity']+=ek
                d['gross']+=gross; d['loss']+=loss_k if basis=='net' else 0
                if a['price'] is None or a['gas'] is None or a['gas']<=0 or (basis=='net' and not gas_valid): continue
                gh=q/1.5 if basis=='gross' else q*1000/(1500-gas_loss)
                fuel=gh*1.5 if basis=='gross' else gh*1.5/(efficiency/100)
                fan=gh*.0105
                for k,v in dict(price_seconds=sec,matched_heat=q,matched_electricity=ek,active_seconds=active,gas_hours=gh,gas_kg=fuel/12.8,gas_fan_kwh=fan,lyfco_cost=ek*a['price'],direct_cost=q*a['price'],gas_cost=fuel*a['gas']+fan*a['price']).items(): d[k]+=v
    # Explicit zeros only for measured counters, not missing energy/cost.
    return dict(schema=2,engine_version='2026.12.0b12',created=int(now.timestamp()),started=int(start) if start is not None else None,ended=int(end) if end is not None else None,config=config,counts=dict(counts),gross=report['gross'],net=report['net'])

if __name__=='__main__':
    cfg=json.loads(base64.b64decode(sys.argv[1],validate=True)); print(json.dumps(replay(Path(__file__).parent,cfg),allow_nan=False,separators=(',',':')))
