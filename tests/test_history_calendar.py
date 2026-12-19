import csv, datetime as dt, importlib.util, tempfile, unittest
from pathlib import Path
from zoneinfo import ZoneInfo
P=Path(__file__).resolve().parents[1]/'legacy/custom_components/climatecentral_history/engine.py'
spec=importlib.util.spec_from_file_location('calendar_engine',P); m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
Z=ZoneInfo('Europe/Stockholm')
FIELDS=['timestamp','mode','fan','watts','heat_w','spot_sek_kwh','gas_sek_kwh_heat','fault_state','defrost_phase','boot','config_ready','outdoor_c']
class Test(unittest.TestCase):
    def test_calendar(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'lyfco_12k_duo_telemetry_v2_2026-12.csv'
            with p.open('w',newline='') as f:
                w=csv.writer(f);w.writerow(FIELDS)
                for t in ['2026-12-13T23:59:30+01:00','2026-12-14T00:00:30+01:00','2026-12-14T00:01:30+01:00','2026-12-14T00:05:30+01:00']:
                    w.writerow([t,'heat','low',1000,2000,2,3,'off','normal','False','True',0])
            raw=p.read_bytes();now=dt.datetime(2026,12,15,tzinfo=Z)
            r=m.calculate(tmp,dt.date(2026,12,14),'month',Z,now)
            self.assertAlmostEqual(r['total']['electricity'],120/3600)
            self.assertAlmostEqual(r['days']['2026-12-13']['electricity'],30/3600)
            self.assertAlmostEqual(r['days']['2026-12-14']['electricity'],90/3600)
            self.assertAlmostEqual(r['total']['cop'],2)
            self.assertAlmostEqual(r['total']['direct_saving'],120/3600*2)
            self.assertIsNone(r['days']['2026-12-15']['cop'])
            self.assertEqual(r['diagnostics']['skipped_intervals'],1)
            w=m.calculate(tmp,dt.date(2026,12,15),'week',Z,now)
            self.assertEqual(w['start'],'2026-12-14');self.assertEqual(w['end'],'2026-12-21')
            self.assertAlmostEqual(w['total']['electricity'],90/3600)
            self.assertEqual(raw,p.read_bytes())
    def test_weighted(self):
        a=m.blank();a.update(heat=4,heat_electricity=3)
        self.assertAlmostEqual(m.summarize(a)['cop'],4/3)
if __name__=='__main__': unittest.main()
