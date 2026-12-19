"""Pure scheduling rules; no HA imports, no device access."""
from datetime import datetime, timedelta, timezone
from math import isfinite
import re

MODES = ('off','heat','cool','dry','fan_only','auto','heat_cool')

def command(mode, temperature=None, fan=None, preset=None):
    if mode not in MODES:
        raise ValueError('Unsupported HVAC mode')
    result = {'mode': mode}
    if mode == 'off':
        if any(x is not None for x in (temperature, fan, preset)):
            raise ValueError('Stop must not contain settings')
        return result
    if temperature is not None:
        if isinstance(temperature, bool) or not isfinite(float(temperature)):
            raise ValueError('Invalid temperature')
        result['temperature'] = float(temperature)
    for key, value in (('fan',fan),('preset',preset)):
        if value is not None:
            if not isinstance(value,str) or not value or len(value)>40:
                raise ValueError('Invalid '+key)
            result[key] = value
    return result

def rule_fields(time, days, enabled=True):
    if not isinstance(time,str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',time):
        raise ValueError('Time must be HH:MM')
    if not days or any(type(d) is not int or d not in range(7) for d in days):
        raise ValueError('Select weekdays 0–6 (Monday–Sunday)')
    return {'time':time,'days':sorted(set(days)),'enabled':bool(enabled)}

def slot(day, rule, tz):
    h,m = map(int,rule['time'].split(':'))
    local = datetime(day.year,day.month,day.day,h,m,tzinfo=tz,fold=0)
    # Skip nonexistent spring-forward times, execute ambiguous autumn slot once.
    if local.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None)!=local.replace(tzinfo=None):
        return None
    return local.timestamp()

def due_rules(rules, now, tz, grace=60):
    today=datetime.fromtimestamp(now,tz).date()
    due=[]
    for r in rules:
        if not r['enabled']: continue
        for day in (today-timedelta(days=1),today):
            if day.weekday() not in r['days']: continue
            key=day.isoformat()
            if r.get('last_day','')>=key: continue
            ts=slot(day,r,tz)
            if ts is not None and ts>=r.get('created',0) and 0<=now-ts<=grace:
                due.append((ts,r,key))
    return due

def next_rule(rules, now, tz):
    today=datetime.fromtimestamp(now,tz).date(); found=[]
    for r in rules:
        if not r['enabled']: continue
        for i in range(8):
            day=today+timedelta(days=i)
            if day.weekday() not in r['days'] or r.get('last_day','')>=day.isoformat(): continue
            ts=slot(day,r,tz)
            if ts is not None and ts>now and ts>=r.get('created',0):
                found.append((ts,r)); break
    if not found: return None
    ts,r=min(found,key=lambda x:(x[0],x[1]['command']['mode']!='off',x[1]['id']))
    return {'at':ts,'id':r['id'],'mode':r['command']['mode']}

def choose(events):
    """Stop wins; otherwise timer wins, then latest due time, then ID."""
    return min(events,key=lambda e:(e['command']['mode']!='off',e['source']!='timer',-e['at'],e['id']))

def timer_due(timer, now, start_grace, stop_grace):
    if not timer or timer['at']>now: return None
    grace=stop_grace if timer['command']['mode']=='off' else start_grace
    return 'due' if now-timer['at']<=grace else 'expired'
