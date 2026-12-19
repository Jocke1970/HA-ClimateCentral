"""Observe legacy telemetry and publish an independent performance preview."""
import asyncio
import datetime as dt
import json
import logging
from pathlib import Path
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.start import async_at_started
import voluptuous as vol
from .engine import calculate, bounded, number
from custom_components.climatecentral_history.engine import read_profile, profile_applies

DOMAIN='climatecentral_performance'
SOURCE='sensor.climatecentral_lyfco_telemetry'
ENTITY='sensor.climatecentral_lyfco_performance_v2'
PREFIX='climatecentral_lyfco_'
CONFIG_SCHEMA=vol.Schema({DOMAIN:vol.Schema({})},extra=vol.ALLOW_EXTRA)
_LOG=logging.getLogger(__name__)


def append_snapshot(directory, stamp, record):
    # Separate supplemental log; existing v1/v2 CSV readers never see this file.
    path=Path(directory)/f'lyfco_12k_duo_performance_v3_{stamp:%Y-%m}.jsonl'
    with path.open('a',encoding='utf-8') as f:
        f.write(json.dumps(record,allow_nan=False,ensure_ascii=False,separators=(',',':'))+'\n')


async def async_setup(hass:HomeAssistant,config):
    directory=hass.config.path('packages','lyfco_12k_duo')
    profile=await hass.async_add_executor_job(read_profile,directory)
    lock=asyncio.Lock(); last_ts=None
    def state(entity):
        s=hass.states.get(entity)
        return s.state if s else None
    def helper(suffix):
        return number(state('input_number.'+PREFIX+suffix))
    def pair(suffix):
        return {fan:helper(suffix+'_'+fan) for fan in ('low','high')}
    def humidity(kind, now):
        entity=state('input_text.'+PREFIX+'rh_'+kind+'_entity') or ''
        s=hass.states.get(entity) if entity.startswith('sensor.') else None
        # Last reported time: unchanged RH can still be regularly reported.
        reported=getattr(s,'last_reported',None) or getattr(s,'last_updated',None)
        age=(now-reported).total_seconds() if reported else None
        return bounded(s.state,0,100) if s and s.attributes.get('unit_of_measurement')=='%' and age is not None and -30<=age<=900 else None
    def publish(data, status, logging_state):
        hass.states.async_set(ENTITY,status,{'friendly_name':'ClimateCentral Performance v2','icon':'mdi:gauge','data':data,'raw_logging':logging_state})
    async def process(new):
        nonlocal last_ts
        async with lock:
            if new is None or new.state in ('unknown','unavailable'):
                publish(None,'unavailable','paused'); return
            raw=new.attributes.get('data',{}).get('sample',{})
            ts=number(raw.get('ts'))
            if ts is None or ts==last_ts: return
            now=dt.datetime.now(dt.timezone.utc)
            if not -30<=now.timestamp()-ts<=150: return
            last_ts=ts
            # Only copy explicitly used raw fields; keep them separate from estimates.
            sample={k:raw.get(k) for k in ('ts','mode','fan','watts','inlet','outlet','room','outdoor','model','fault','action','boot','config_ready','price','gas','internal','target')}
            # b12 marks boot on config-not-ready; conservatively skip those samples.
            # Recheck source climate mode and fan to avoid mixed state at mode switches.
            climate=hass.states.get('climate.lyfco_12k_duo')
            sample['source_fresh']=bool(climate and climate.state==sample['mode'] and climate.attributes.get('fan_mode')==sample['fan'])
            sample['fault']=state('binary_sensor.lyfco_12k_duo_problem')
            defrost=hass.states.get('sensor.climatecentral_lyfco_defrost')
            sample['defrost']='suspected' if defrost and defrost.attributes.get('data',{}).get('event') and sample['mode']=='heat' else None
            cfg={'heat_supply':pair('supply'),'heat_exhaust':pair('exhaust'),'cool_supply':pair('cool_supply'),'cool_exhaust':pair('cool_exhaust'),
                 'heat_threshold':300,'cool_threshold':helper('cool_threshold'), 'hose':state('input_select.'+PREFIX+'hose_mode'),
                 'rh':{kind:humidity(kind,now) for kind in ('inlet','outlet','room','outdoor')}}
            if sample['mode']=='heat' and cfg['hose']=='single_hose' and profile_applies(profile,ts):
                sample['model']='field_calibration_v1'
                cfg.update(heat_supply=profile['heat_supply'],heat_exhaust=profile['heat_exhaust'],field_profile=profile)
            result=calculate(sample,cfg)
            if sample['model']=='field_calibration_v1':
                result.update(quality='estimated',measured=False,installation=profile['installation'])
            logstate='disabled'
            if state('input_boolean.'+PREFIX+'monthly_csv')=='on':
                stamp=dt.datetime.fromtimestamp(ts,dt.timezone.utc).astimezone(dt.timezone.utc)
                from zoneinfo import ZoneInfo
                stamp=stamp.astimezone(ZoneInfo(hass.config.time_zone))
                record={'schema':3,'timestamp':stamp.isoformat(),'sample':sample,'config':cfg,'result':result}
                try:
                    await hass.async_add_executor_job(append_snapshot,directory,stamp,record);logstate='written'
                except (OSError,ValueError,TypeError):
                    _LOG.exception('ClimateCentral supplemental log failed');logstate='error'
            publish(result,result['reason'],logstate)
    async def changed(event):
        await process(event.data.get('new_state'))
    async def started(_hass):
        cancel=async_track_state_change_event(hass,[SOURCE],changed)
        hass.bus.async_listen_once('homeassistant_stop',lambda event:cancel())
        # Wait for the next new minute sample rather than replaying restored state.
    publish(None,'starting','paused')
    async_at_started(hass,started)
    return True
