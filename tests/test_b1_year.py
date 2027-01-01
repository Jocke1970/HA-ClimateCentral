"""January release: rollover and live ratio presentation invariants."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo
from custom_components.climatecentral.native import append,aggregate
from custom_components.climatecentral.pricing import live_costs,price_settings,advance_months,matched_month
from test_native import record,ENTITY
from test_dev13 import price

Z=ZoneInfo("Europe/Stockholm")
MID=dt.datetime(2027,1,1,tzinfo=Z)

class JanuaryTest(unittest.TestCase):
    def test_year_boundary_native_calendar_and_cost(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            for i,offset in enumerate((-90,-30,30,90),1):
                now=MID+dt.timedelta(seconds=offset)
                r=record(now,i)
                r["sample"].update(price=price(now,2 if offset<0 else 3)["price"])
                append(p,r,now)
            before={x.name:x.read_bytes() for x in p.iterdir()}
            dec=aggregate(p,ENTITY,dt.date(2026,12,31),"month",Z,MID+dt.timedelta(minutes=3))
            jan=aggregate(p,ENTITY,MID.date(),"month",Z,MID+dt.timedelta(minutes=3))
            week=aggregate(p,ENTITY,MID.date(),"week",Z,MID+dt.timedelta(minutes=3))
            self.assertEqual(dec["total"]["meter_seconds"],90)
            self.assertEqual(jan["total"]["meter_seconds"],90)
            self.assertEqual(week["total"]["meter_seconds"],180)
            self.assertEqual(dec["total"]["priced_meter_seconds"],60)
            self.assertEqual(jan["total"]["priced_meter_seconds"],60)
            self.assertAlmostEqual(dec["total"]["meter_cost_sek"],800*60/3600000*2)
            self.assertAlmostEqual(jan["total"]["meter_cost_sek"],800*60/3600000*3)
            self.assertEqual(before,{x.name:x.read_bytes() for x in p.iterdir()})
            self.assertIsNone(matched_month({"month":dec},"2027-01","monthly"))

    def test_ratio_without_price_and_modes(self):
        cfg=price_settings({})
        op={"mode":"heat","watts":800,"fault_status":"clear","compressor_est":True}
        result={"mode":"heat","reason":"ready","compressor_est":True,"ts":MID.timestamp(),"gross_sensible_ratio":2.4,"net_sensible_ratio":-0.2}
        def calculate(p=None):
            return live_costs(cfg,{"value":p},None,op,result,None,{},MID)
        d=calculate()
        self.assertEqual(d["efficiency_ratios"]["gross_sensible"],2.4)
        self.assertIsNone(d["thermal_sek_kwh"]["gross_sensible"])
        self.assertEqual(d["efficiency_ratios"]["net_sensible"],-.2)
        d=calculate(2)
        self.assertAlmostEqual(d["thermal_sek_kwh"]["gross_sensible"],2/2.4)
        self.assertIsNone(d["thermal_sek_kwh"]["net_sensible"])
        for changed in ({"reason":"inactive"},{"ts":MID.timestamp()-151},{"mode":"cool"},{"compressor_est":False}):
            orig=result.copy()
            result.update(changed)
            self.assertIsNone(calculate(2)["efficiency_ratios"]["gross_sensible"])
            result.update(orig)
        op["mode"]=result["mode"]="cool"
        result.update(gross_total_ratio=3,net_total_ratio=2)
        self.assertEqual(calculate(2)["efficiency_ratios"]["gross_total"],3)
