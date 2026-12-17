"""Development-only regression coverage for outage observations and migration."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo
from custom_components.climatecentral.connectivity import ConnectivityLedger, classify
from custom_components.climatecentral.preview import operation_preview, performance_preview
from custom_components.climatecentral.staging import stage
from custom_components.climatecentral.cooling_history import aggregate

ZONE = ZoneInfo("Europe/Stockholm")
ENTITY = "climate.lyfco_12k_duo"
NOW = dt.datetime(2026,12,17,18,tzinfo=dt.timezone.utc)
TS = NOW.timestamp()


class Outages(unittest.TestCase):
    def test_disconnect_reconnect_and_fault_independent(self):
        ledger=ConnectivityLedger(ENTITY,ZONE)
        for offset,state in [(0,'heat'),(60,'unavailable'),(120,'unavailable'),(150,'off'),(180,'off')]:
            ledger.observe(TS+offset,classify(state))
        r=ledger.report(TS+180)
        self.assertEqual(r['today']['outages'],1)
        self.assertEqual(r['today']['disconnected_seconds'],90)
        self.assertEqual(r['today']['availability_pct'],50)
        self.assertEqual(r['last_outage']['end_reason'],'reconnected')
        self.assertEqual(r['connected_since'],TS+150)
        states={ENTITY:NS(state='unavailable'), 'binary_sensor.test':NS(state='on',attributes={'fault_code':None}),
                'sensor.power':NS(state='793',attributes={'unit_of_measurement':'W'},last_reported=NOW),
                'sensor.lyfco_12k_duo_energy_daily':NS(state='3.7',attributes={'unit_of_measurement':'kWh'})}
        cfg=dict(entity=ENTITY,fault_entity='binary_sensor.test',power_entity='sensor.power',legacy_history=True)
        status, op=operation_preview(states,cfg,NOW)
        self.assertEqual(status,'above_threshold')
        self.assertEqual(op['fault_status'],'unverified')
        self.assertEqual(op['watts'],793)
        self.assertEqual(op['energy_today_kwh'],3.7)
        self.assertEqual(performance_preview(states,cfg,None,NOW),('communication_unavailable',None))
        self.assertIsNone(operation_preview(states,cfg,NOW+dt.timedelta(seconds=181))[1]['watts'])

    def test_restart_never_counts_unobserved_gap(self):
        ledger=ConnectivityLedger(ENTITY,ZONE)
        ledger.observe(TS,'connected');ledger.observe(TS+30,'disconnected');ledger.observe(TS+60,'disconnected')
        restored=ConnectivityLedger(ENTITY,ZONE,ledger.export())
        restored.observe(TS+3600,'disconnected')
        restored.observe(TS+3660,'connected')
        r=restored.report(TS+3660)
        self.assertEqual(r['today']['disconnected_seconds'],90)
        self.assertEqual(r['today']['outages'],1)
        self.assertEqual(r['today']['partial_outages'],1)
        self.assertEqual(restored.events[-2]['end_reason'],'ha_restart')
        restored.observe(TS+4000,'disconnected')
        self.assertEqual(restored.report(TS+4000)['today']['partial_outages'],2)
        self.assertEqual(restored.report(TS+4000)['today']['disconnected_seconds'],90)

    def test_midnight_and_unknown(self):
        midnight=dt.datetime(2026,12,18,tzinfo=ZONE).timestamp()
        ledger=ConnectivityLedger(ENTITY,ZONE)
        ledger.observe(midnight-60,'connected')
        ledger.observe(midnight-30,'disconnected')
        ledger.observe(midnight+30,'unknown')
        ledger.observe(midnight+60,'connected')
        self.assertEqual(ledger.days['2026-12-17']['disconnected_seconds'],30)
        self.assertEqual(ledger.days['2026-12-18']['disconnected_seconds'],30)
        self.assertEqual(ledger.days['2026-12-18']['unknown_seconds'],30)
        self.assertEqual(ledger.report(midnight+60)['month']['outages'],1)


class Staging(unittest.TestCase):
    def test_copy_is_local_immutable_and_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            path=root/'.storage/climatecentral_scheduler.climate_lyfco_12k_duo.json'
            path.parent.mkdir()
            path.write_text(json.dumps({'version':1,'data':{'timer':{'id':'t','at':TS-1,'command':{'mode':'heat'}},'rules':[],'schedule_enabled':True,'last':{'status':'reserved'}}}))
            data=root/'packages/lyfco_12k_duo/lyfco_12k_duo_telemetry_2026-12.csv'
            data.parent.mkdir(parents=True);data.write_text('timestamp,mode,watts\n')
            before=path.read_bytes(),data.read_bytes()
            first=stage(root,'entry',ENTITY,True)
            second=stage(root,'entry',ENTITY,True)
            self.assertEqual(first,second)
            self.assertFalse(first['control_enabled'])
            generation=root/'.storage/climatecentral_migration/entry'/first['generation']
            self.assertEqual((generation/path.relative_to(root)).read_bytes(),before[0])
            self.assertEqual((generation/data.relative_to(root)).read_bytes(),before[1])
            self.assertEqual((path.read_bytes(),data.read_bytes()),before)
            (generation/data.relative_to(root)).write_text('corrupt')
            with self.assertRaises(ValueError):stage(root,'entry',ENTITY,True)
            self.assertEqual((path.read_bytes(),data.read_bytes()),before)

    def test_invalid_storage_never_staged(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p=root/'.storage/climatecentral_scheduler.climate_lyfco_12k_duo.json'
            p.parent.mkdir();p.write_text('{broken')
            with self.assertRaises(ValueError):stage(root,'entry',ENTITY,True)
            self.assertEqual(p.read_text(),'{broken')
            self.assertEqual(list((root/'.storage/climatecentral_migration/entry').iterdir()),[])


class Cooling(unittest.TestCase):
    def test_weighted_eer_and_gaps(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'lyfco_12k_duo_performance_v3_2026-12.jsonl'
            def record(offset, power=1000, flow=300, mode='cool'):
                stamp=NOW+dt.timedelta(seconds=offset)
                sample=dict(ts=stamp.timestamp(),mode=mode,fan='low',watts=power,inlet=30,outlet=20,room=30,outdoor=35,
                            fault='off',action='cooling',boot=False,source_fresh=True,config_ready=True)
                return dict(schema=3,timestamp=stamp.isoformat(),sample=sample,config=dict(cool_supply={'low':flow,'high':400},cool_exhaust={'low':200,'high':300},hose='single_hose'))
            records=[record(0),record(60,500),record(120,500,flow=350),record(180,500,flow=350),record(400)]
            p.write_text('\n'.join(json.dumps(r) for r in records)+'\n')
            before=p.read_bytes()
            result=aggregate(td,NOW.astimezone(ZONE).date(),'month',ZONE,NOW+dt.timedelta(seconds=500))
            gross=result['total']['gross_sensible'];net=result['total']['net_sensible']
            self.assertEqual(gross['seconds'],120)
            self.assertAlmostEqual(gross['electricity_kwh'],(750+500)/60/1000)
            self.assertAlmostEqual(gross['eer'],(.335*300*10+.335*350*10)/(750+500))
            self.assertLess(net['eer'],gross['eer'])
            self.assertIsNone(result['total']['gross_total']['eer'])
            self.assertEqual(p.read_bytes(),before)
