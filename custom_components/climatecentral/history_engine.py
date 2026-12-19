"""Read-only calendar aggregation. Raw samples are never modified.
Results are interval estimates, not meter readings. All intervals use local calendar days.
"""
import csv
import datetime as dt
import math
import json
from collections import defaultdict
from pathlib import Path

MODES = {'heat', 'cool', 'dry', 'fan_only', 'off', 'auto', 'heat_cool'}
LEGACY = 'timestamp,mode,fan,room_c,internal_c,target_c,inlet_c,outlet_c,delta_c,watts,heat_w,cop,heating_compressor_est,spot_sek_kwh,gas_sek_kwh_heat,internal_minus_room_c,internal_minus_inlet_c'.split(',')

def number(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (ValueError, TypeError):
        return None


def read_profile(directory):
    p = Path(directory) / 'lyfco_field_profile.json'
    if not p.exists(): return None
    cfg = json.loads(p.read_text(encoding='utf-8'))
    if cfg.get('id') != 'field_calibration_v1' or cfg.get('installation') != 'single_hose_xps_flexit' or cfg.get('quality') != 'estimated':
        raise ValueError('Invalid field profile identity')
    def stamp(key):
        value = dt.datetime.fromisoformat(cfg[key])
        if value.tzinfo is None: raise ValueError('Profile requires offset')
        return value.timestamp()
    start = stamp('valid_from'); end = stamp('valid_until') if cfg.get('valid_until') else None
    if end is not None and end <= start: raise ValueError('Invalid profile window')
    for key in ('heat_supply','heat_exhaust'):
        for fan in ('low','high'):
            v=number(cfg[key][fan])
            if v is None or not 1 <= v <= 1500: raise ValueError('Invalid field airflow')
            cfg[key][fan]=v
    return cfg


def profile_applies(cfg, stamp):
    return bool(cfg and stamp >= dt.datetime.fromisoformat(cfg['valid_from']).timestamp() and (not cfg.get('valid_until') or stamp < dt.datetime.fromisoformat(cfg['valid_until']).timestamp()))


def field_sample(row, cfg, stamp):
    if not profile_applies(cfg,stamp) or row.get('mode')!='heat' or row.get('fan') not in ('low','high'): return None
    if row.get('hose_mode') not in (None,'','single_hose') or row.get('fault_state') not in (None,'','off') or row.get('defrost_phase') not in (None,'','normal') or row.get('hvac_action') in ('defrost','defrosting','cooling','drying'): return None
    w=number(row.get('watts'))
    if w is None or w<0: return None
    # Respect logged compressor estimate; fallback only when legacy field is absent.
    active=row.get('heating_compressor_est','').lower()
    if active not in ('true','false',''): return None
    if active=='false' or (not active and w<300):
        if w>=300: return None
        return (0.,0.)  # assumed no forced exhaust during standby
    if w<300 or row.get('hvac_action') in ('idle','off','fan','fan_only'): return None
    ti,to,room,out=(number(row.get(k)) for k in ('inlet_c','outlet_c','room_c','outdoor_c'))
    if ti is None or to is None or not (-40<=ti<to<=60): return None
    gross=.335*cfg['heat_supply'][row['fan']]*(to-ti)
    net=gross-.335*cfg['heat_exhaust'][row['fan']]*(room-out) if room is not None and out is not None and -40<=room<=60 and -40<=out<=60 else None
    return gross,net


def field_blank():
    return dict(seconds=0.,electricity=0.,heat=0.,matched_seconds=0.,cost=0.,gas_cost=0.,direct_cost=0.)


def field_summary(d):
    return dict(d,cop=d['heat']/d['electricity'] if d['electricity']>0 else None,
                gas_saving=d['gas_cost']-d['cost'] if d['matched_seconds'] else None,
                direct_saving=d['direct_cost']-d['cost'] if d['matched_seconds'] else None)


def comparison_blank():
    return dict(seconds=0.,electricity=0.,active_seconds=0.,outdoor_seconds=0.,outdoor_sum=0.,gap_seconds=0.,gap_sum=0.)


def comparison_summary(d):
    return dict(d,mean_w=1000*d['electricity']*3600/d['seconds'] if d['seconds'] else None,
                duty=d['active_seconds']/d['seconds'] if d['seconds'] else None,
                outdoor=d['outdoor_sum']/d['outdoor_seconds'] if d['outdoor_seconds'] else None,
                room_inlet=d['gap_sum']/d['gap_seconds'] if d['gap_seconds'] else None)


def bounds(anchor, view):
    if view == 'week':
        start = anchor - dt.timedelta(days=anchor.weekday())
        return start, start + dt.timedelta(days=7)
    if view != 'month':
        raise ValueError('Invalid calendar view')
    start = anchor.replace(day=1)
    return start, (start.replace(day=28) + dt.timedelta(days=4)).replace(day=1)


def load_rows(directory, start, end, zone, diagnostics):
    # Read adjacent months too, for intervals spanning midnight/month boundaries.
    first = start - dt.timedelta(days=1)
    last = end + dt.timedelta(days=1)
    months = {first.strftime('%Y-%m'), start.strftime('%Y-%m'), end.strftime('%Y-%m'), last.strftime('%Y-%m')}
    paths = [Path(directory) / 'lyfco_12k_duo_telemetry.csv']
    paths += [p for p in Path(directory).glob('lyfco_12k_duo_telemetry_*.csv') if p.stem[-7:] in months]
    result = {}
    conflict = set()
    lo = dt.datetime.combine(start, dt.time(), zone).timestamp() - 90
    hi = dt.datetime.combine(end, dt.time(), zone).timestamp() + 90
    for path in sorted(set(paths)):
        if not path.is_file():
            continue
        with path.open(newline='', encoding='utf-8-sig') as f:
            reader = csv.reader(f)
            head = next(reader, None)
            if not head:
                continue
            if {'timestamp','mode','watts'}.issubset(head):
                rows = reader
            elif path.name == 'lyfco_12k_duo_telemetry.csv' and len(head)==len(LEGACY):
                from itertools import chain
                rows = chain([head], reader); head = LEGACY
            else:
                diagnostics['unsupported_files'] += 1; continue
            rank = 2 if 'boot' in head else 1 if 'outdoor_c' in head else 0
            for cells in rows:
                try:
                    if len(cells) != len(head): raise ValueError('row width')
                    row = dict(zip(head, cells)); t = dt.datetime.fromisoformat(row['timestamp'])
                    if t.tzinfo is None: raise ValueError('naive timestamp')
                    stamp = t.timestamp()
                except (ValueError, TypeError, KeyError, OverflowError):
                    diagnostics['invalid_rows'] += 1; continue
                if not lo <= stamp <= hi: continue
                if stamp in result:
                    old_rank, old = result[stamp]; diagnostics['duplicates'] += 1
                    if rank < old_rank: continue
                    if rank == old_rank:
                        if old != row: conflict.add(stamp)
                        continue
                    conflict.discard(stamp)
                result[stamp] = (rank, row)
    diagnostics['conflicts'] = len(conflict)
    # Keep conflict markers so intervals across a conflicting sample are not joined.
    return [(t, None if t in conflict else r) for t, (_, r) in sorted(result.items())]


def blank():
    return dict(observed_seconds=0., electric_seconds=0., electricity=0., cost_seconds=0., cost=0., heat_seconds=0., heat=0., heat_electricity=0., heat_matched_seconds=0., heat_matched=0., heat_cost=0., direct_cost=0., gas_cost=0., heat_active_seconds=0., cool_seconds=0., cool=0., cool_electricity=0., cool_cost_seconds=0., cool_cost=0., outdoor_seconds=0., outdoor_degree_seconds=0.)


def summarize(d):
    out = dict(d)
    def ratio(a,b): return a/b if b>0 else None
    out.update(cop=ratio(d['heat'],d['heat_electricity']), eer=ratio(d['cool'],d['cool_electricity']), outdoor=ratio(d['outdoor_degree_seconds'],d['outdoor_seconds']), gas_saving=d['gas_cost']-d['heat_cost'] if d['heat_matched_seconds'] else None, direct_saving=d['direct_cost']-d['heat_cost'] if d['heat_matched_seconds'] else None)
    return out


def bad_sample(row):
    return row is None or row.get('boot','').lower()=='true' or row.get('config_ready','').lower()=='false' or row.get('mode') not in MODES


def heat_w(row):
    # Original model: use contemporaneously calculated heat, not current helper values.
    # Exclude active defrost, fault, and ambiguous powered states.
    if row.get('fault_state')=='on' or row.get('defrost_phase')=='suspected' or row.get('hvac_action') in ('defrost','defrosting','cooling','drying'):
        return None
    w = number(row.get('watts'))
    h = number(row.get('heat_w'))
    return h if w is not None and w>=0 and h is not None and h>=0 else None


def calculate(directory, anchor, view, zone, now=None, before=None):
    start,end = bounds(anchor, view)
    now = now or dt.datetime.now(zone)
    limit = now.timestamp()
    diagnostics = defaultdict(int)
    rows = load_rows(directory,start,end,zone,diagnostics)
    profile=read_profile(directory)
    field={}
    boundary=dt.datetime.fromisoformat(profile['valid_from']).timestamp() if profile else None
    compare={k:comparison_blank() for k in ('before','after')}
    days = {(start+dt.timedelta(days=i)).isoformat():blank() for i in range((end-start).days)}
    field={k:{'gross':field_blank(),'net':field_blank()} for k in days}
    for (ta,a),(tb,b) in zip(rows, rows[1:]):
        sec=tb-ta
        if tb>limit or not 0<sec<=90 or bad_sample(a) or bad_sample(b):
            diagnostics['skipped_intervals']+=1; continue
        wa,wb=number(a.get('watts')),number(b.get('watts'))
        if wa is None or wb is None or min(wa,wb)<0:
            diagnostics['invalid_power']+=1; continue
        if a['mode']!=b['mode']:
            diagnostics['mode_transitions']+=1; continue
        pa=number(a.get('spot_sek_kwh')); gas=number(a.get('gas_sek_kwh_heat'))
        ha,hb=heat_w(a),heat_w(b)
        heat_valid=a['mode']=='heat' and a.get('fan')==b.get('fan') and ha is not None and hb is not None
        fa,fb=field_sample(a,profile,ta),field_sample(b,profile,tb)
        field_valid=fa is not None and fb is not None and a.get('fan')==b.get('fan')
        if field_valid and (not a.get('hose_mode') or not b.get('hose_mode') or not a.get('fault_state') or not b.get('fault_state')):
            diagnostics['field_intervals_assumed_metadata']+=1
        cursor=ta
        interval_end=min(tb,before) if before is not None else tb
        while cursor<interval_end:
            local=dt.datetime.fromtimestamp(cursor,zone)
            midnight=dt.datetime.combine(local.date()+dt.timedelta(days=1),dt.time(),zone).timestamp()
            stop=min(interval_end,midnight); duration=stop-cursor; key=local.date().isoformat()
            if key in days:
                d=days[key]
                # Trapezoidal integration, including exact fractional intervals at midnight.
                def integral(x,y):
                    l=x+(y-x)*(cursor-ta)/sec; r=x+(y-x)*(stop-ta)/sec
                    return (l+r)*duration/7200000
                ek=integral(wa,wb)
                d['observed_seconds']+=duration; d['electric_seconds']+=duration; d['electricity']+=ek
                if pa is not None: d['cost_seconds']+=duration; d['cost']+=ek*pa
                oa,ob=number(a.get('outdoor_c')),number(b.get('outdoor_c'))
                if oa is not None and ob is not None:
                    d['outdoor_seconds']+=duration; d['outdoor_degree_seconds']+=integral(oa,ob)*3600000
                if boundary is not None and a['mode']=='heat':
                    for name,lo,hi in [('before',boundary-86400,boundary),('after',boundary,boundary+86400)]:
                        l,r=max(cursor,lo),min(stop,hi)
                        if r>l:
                            c=compare[name]; dur=r-l
                            def mean(x,y): return x+(y-x)*((l+r)/2-ta)/sec
                            c['seconds']+=dur;c['electricity']+=mean(wa,wb)*dur/3600000
                            c['active_seconds']+=mean(float(wa>=300),float(wb>=300))*dur
                            if oa is not None and ob is not None:
                                c['outdoor_seconds']+=dur;c['outdoor_sum']+=mean(oa,ob)*dur
                            ra,rb,ia,ib=(number(row.get(k)) for row,k in ((a,'room_c'),(b,'room_c'),(a,'inlet_c'),(b,'inlet_c')))
                            if None not in (ra,rb,ia,ib):
                                c['gap_seconds']+=dur;c['gap_sum']+=mean(ra-ia,rb-ib)*dur
                if field_valid:
                    for i,basis in enumerate(('gross','net')):
                        if fa[i] is None or fb[i] is None: continue
                        f=field[key][basis]; q=integral(fa[i],fb[i])
                        f['seconds']+=duration; f['electricity']+=ek; f['heat']+=q
                        if pa is not None and gas is not None and gas>0:
                            # Signed heat for COP; zero replacement cost for nonpositive useful heat.
                            replacement=max(0.,q)
                            f['matched_seconds']+=duration; f['cost']+=ek*pa
                            f['direct_cost']+=replacement*pa;f['gas_cost']+=replacement*gas+replacement/1.5*.0105*pa
                if heat_valid:
                    q=integral(ha,hb); d['heat_seconds']+=duration; d['heat']+=q; d['heat_electricity']+=ek
                    d['heat_active_seconds']+=duration*(int(ha>0)+int(hb>0))/2
                    if pa is not None and gas is not None and gas>0:
                        d['heat_matched_seconds']+=duration; d['heat_matched']+=q; d['heat_cost']+=ek*pa; d['direct_cost']+=q*pa; d['gas_cost']+=q*gas+q/1.5*.0105*pa
            cursor=stop
    total=blank()
    for d in days.values():
        for k,v in d.items(): total[k]+=v
    field_total={k:field_blank() for k in ('gross','net')}
    for day in field.values():
        for basis,d in day.items():
            for k,v in d.items(): field_total[basis][k]+=v
    field_report={'profile':profile,'days':{day:{k:field_summary(v) for k,v in x.items()} for day,x in field.items()},'total':{k:field_summary(v) for k,v in field_total.items()},'comparison_24h':{k:comparison_summary(v) for k,v in compare.items()}} if profile else None
    return {'field':field_report,'version':2,'view':view,'start':start.isoformat(),'end':end.isoformat(),'generated':now.isoformat(),'basis':'original_gross','days':{k:summarize(v) for k,v in days.items()},'total':summarize(total),'diagnostics':dict(diagnostics)}
