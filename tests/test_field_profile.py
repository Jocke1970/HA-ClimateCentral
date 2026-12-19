import csv, datetime as dt, importlib.util, shutil, tempfile, unittest
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]
def mod(name,path):
    s=importlib.util.spec_from_file_location(name,ROOT/path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
h=mod('hist','legacy/custom_components/climatecentral_history/engine.py');p=mod('perf','legacy/custom_components/climatecentral_performance/engine.py')
Z=ZoneInfo('Europe/Stockholm')
class Field(unittest.TestCase):
    def test_profile_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp);shutil.copy(ROOT/'packages/lyfco_12k_duo/lyfco_field_profile.json',tmp)
            cfg=h.read_profile(tmp);self.assertEqual(cfg['heat_supply']['low'],340)
            path=tmp/'lyfco_12k_duo_telemetry_v2_2026-12.csv'
            keys='timestamp mode fan watts heat_w spot_sek_kwh gas_sek_kwh_heat fault_state defrost_phase boot config_ready outdoor_c inlet_c outlet_c room_c hose_mode heating_compressor_est'.split()
            start=dt.datetime(2026,12,15,20,58,tzinfo=Z)
            with path.open('w',newline='') as f:
                writer=csv.writer(f);writer.writerow(keys)
                for i in range(6):
                    writer.writerow([(start+dt.timedelta(minutes=i)).isoformat(),'heat','low',850,1000,2,3,'off','normal','False','True',5,17,35,19,'single_hose','True'])
            raw=path.read_bytes();r=h.calculate(tmp,dt.date(2026,12,15),'month',Z,dt.datetime(2026,12,17,tzinfo=Z));a=r['field']['total'];self.assertEqual(a['gross']['seconds'],180)
            self.assertAlmostEqual(r['total']['heat'],5/60)
            self.assertAlmostEqual(a['gross']['heat'],.335*340*18*180/3600000)
            self.assertAlmostEqual(a['net']['cop'],(.335*340*18-.335*230*14)/850)
            self.assertAlmostEqual(a['gross']['electricity'],850*180/3600000)
            self.assertEqual(r['field']['comparison_24h']['before']['seconds'],120)
            self.assertEqual(r['field']['comparison_24h']['after']['seconds'],180)
            self.assertEqual(path.read_bytes(),raw)
            self.assertEqual(r['field']['days']['2026-12-14']['gross']['seconds'],0)
            self.assertIsNone(r['field']['days']['2026-12-14']['gross']['cop'])
            # Missing outdoor cannot silently become zero; explicit wrong installation cannot replay.
            row=dict(mode='heat',fan='low',watts='850',inlet_c='17',outlet_c='35',room_c='19',hose_mode='single_hose')
            stamp=dt.datetime(2026,12,16,tzinfo=Z).timestamp()
            self.assertIsNone(h.field_sample(row,cfg,stamp)[1])
            self.assertIsNone(h.field_sample(dict(row,hose_mode='dual_hose'),cfg,stamp))
            self.assertIsNone(h.field_sample(dict(row,fault_state='on'),cfg,stamp))
            self.assertIsNone(h.field_sample(dict(row,defrost_phase='suspected'),cfg,stamp))
            self.assertIsNone(h.field_sample(row,cfg,start.timestamp()))
            self.assertEqual(h.field_sample(dict(row,watts='8'),cfg,stamp),(0,0))
            self.assertIsNone(h.field_sample(row,dict(cfg,valid_until='2026-12-16T00:00:00+01:00'),stamp))
    def test_live_field(self):
        cfg=dict(heat_supply={'low':340,'high':375},heat_exhaust={'low':230,'high':340},hose='single_hose')
        row=dict(mode='heat',fan='low',model='field_calibration_v1',watts=850,inlet=17,outlet=35,room=19,outdoor=5,boot=False,fault='off',source_fresh=True,config_ready=True)
        r=p.calculate(row,cfg);self.assertFalse(r['measured']);self.assertAlmostEqual(r['gross_sensible_ratio'],.335*340*18/850)
        self.assertAlmostEqual(r['net_sensible_ratio'],(.335*340*18-.335*230*14)/850)
if __name__=='__main__':unittest.main()
