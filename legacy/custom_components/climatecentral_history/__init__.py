"""Calendar and milestone pilot. No climate services are called."""
import asyncio
import datetime as dt
import json
import logging
import os
import tempfile
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.storage import Store
from .engine import calculate

DOMAIN='climatecentral_history'
ENTITY='sensor.climatecentral_lyfco_calendar'
_LOG=logging.getLogger(__name__)
CATEGORIES=('hardware','calibration','maintenance','software','note')
CONFIG_SCHEMA=vol.Schema({DOMAIN:vol.Schema({})},extra=vol.ALLOW_EXTRA)

def write_month(directory, report):
    field=report.get('field')
    original={k:v for k,v in report.items() if k!='field'}
    name='lyfco_12k_duo_daily_'+report['start'][:7]+'.json'
    if report['total']['observed_seconds'] or not (Path(directory)/name).exists():
        _write_report(directory, name, original)
    if field and field['total']['gross']['seconds']>0:
        _write_report(directory, 'lyfco_12k_duo_field_v1_'+report['start'][:7]+'.json', dict(field,start=report['start'],end=report['end'],generated=report['generated'],diagnostics=report['diagnostics']))

def _write_report(directory, filename, report):
    # Materialized summary is derived data, never a source log. Atomic replacement.
    path=Path(directory)/filename
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.cc-history-')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            json.dump(report,f,ensure_ascii=False,allow_nan=False); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

async def async_setup(hass:HomeAssistant,config):
    zone=ZoneInfo(hass.config.time_zone)
    directory=hass.config.path('packages','lyfco_12k_duo')
    store=Store(hass,1,DOMAIN+'.milestones')
    saved=await store.async_load()
    milestones=[] if saved is None else saved.get('items')
    if not isinstance(milestones,list): raise HomeAssistantError('Invalid milestone storage')
    if not (saved or {}).get('dev3_seeded'):
        seeds=[('2026-12-10',None,'Start av prestandamätning','note'),('2026-12-15','21:00','XPS-skiva och Flexit kallrasskydd (ca 21:00)','hardware'),('2026-12-16',None,'Field Calibration V1 – uppskattade luftflöden','calibration')]
        for day,time,title,category in seeds:
            if not any(m.get('date')==day and m.get('category')==category for m in milestones):
                milestones.append({'id':uuid4().hex,'date':day,'time':time,'title':title,'category':category})
        await store.async_save({'items':milestones,'dev3_seeded':True})
    selection={'anchor':dt.datetime.now(zone).date(),'view':'month'}
    lock=asyncio.Lock(); last=None; last_closed_month=None
    def publish(report,status='ready'):
        visible=[m for m in milestones if report and report['start']<=m['date']<report['end']]
        hass.states.async_set(ENTITY,status,{'friendly_name':'ClimateCentral Economy Calendar','icon':'mdi:calendar-month','data':report,'milestones':visible,'time_zone':str(zone)})
    async def compute(anchor,view):
        return await hass.async_add_executor_job(calculate,directory,anchor,view,zone)
    async def refresh(_=None):
        nonlocal last,last_closed_month
        async with lock:
            try:
                today=dt.datetime.now(zone).date(); month=today.replace(day=1)
                current=await compute(today,'month')
                await hass.async_add_executor_job(write_month,directory,current)
                previous=month-dt.timedelta(days=1)
                if last_closed_month!=previous.strftime('%Y-%m'):
                    closed=await compute(previous,'month')
                    if closed['total']['observed_seconds']:
                        await hass.async_add_executor_job(write_month,directory,closed)
                    last_closed_month=previous.strftime('%Y-%m')
                if selection['view']=='month' and selection['anchor'].strftime('%Y-%m')==today.strftime('%Y-%m'):
                    last=current
                else: last=await compute(selection['anchor'],selection['view'])
                publish(last)
            except Exception:
                _LOG.exception('ClimateCentral calendar refresh failed'); publish(last,'error')
    async def load(call):
        nonlocal last
        try: anchor=dt.date.fromisoformat(call.data['date'])
        except ValueError as err: raise HomeAssistantError('Invalid calendar date') from err
        if not 2000<=anchor.year<=2100: raise HomeAssistantError('Calendar year out of range')
        async with lock:
            report=await compute(anchor,call.data['view'])
            if report['view']=='month' and report['total']['observed_seconds']:
                await hass.async_add_executor_job(write_month,directory,report)
            selection.update(anchor=anchor,view=call.data['view']); last=report; publish(last)
    async def modify(call):
        nonlocal milestones
        async with lock:
            data=call.data; rid=data.get('id'); updated=[dict(m) for m in milestones]
            if call.service=='delete_milestone':
                if not any(m['id']==rid for m in updated): raise HomeAssistantError('Milestone not found')
                updated=[m for m in updated if m['id']!=rid]
            else:
                try: day=dt.date.fromisoformat(data['date']).isoformat()
                except ValueError as err: raise HomeAssistantError('Invalid milestone date') from err
                title=data['title'].strip()
                if not title or len(title)>120: raise HomeAssistantError('Title must be 1–120 characters')
                if rid and not any(m['id']==rid for m in updated): raise HomeAssistantError('Milestone not found')
                updated=[m for m in updated if m['id']!=rid]
                if len(updated)>=1000: raise HomeAssistantError('Milestone limit reached')
                time=data.get('time') or None
                if time is not None:
                    try:
                        if len(time)!=5 or dt.time.fromisoformat(time).strftime('%H:%M')!=time: raise ValueError()
                    except ValueError as err: raise HomeAssistantError('Invalid milestone time (HH:MM)') from err
                updated.append({'id':rid or uuid4().hex,'date':day,'time':time,'title':title,'category':data['category']})
            await store.async_save({'items':updated,'dev3_seeded':True}); milestones=updated; publish(last)
    async_register_admin_service(hass,DOMAIN,'load_period',load,schema=vol.Schema({vol.Required('date'):str,vol.Required('view'):vol.In(('week','month'))}))
    async_register_admin_service(hass,DOMAIN,'save_milestone',modify,schema=vol.Schema({vol.Optional('id'):str,vol.Required('date'):str,vol.Required('title'):str,vol.Optional('time'):str,vol.Required('category'):vol.In(CATEGORIES)}))
    async_register_admin_service(hass,DOMAIN,'delete_milestone',modify,schema=vol.Schema({vol.Required('id'):str}))
    publish(None,'starting')
    async def started(_hass):
        await refresh(); cancel=async_track_time_interval(hass,refresh,dt.timedelta(minutes=5))
        hass.bus.async_listen_once('homeassistant_stop',lambda event:cancel())
    async_at_started(hass,started)
    return True
