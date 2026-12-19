"""Variable gross price contract and interval economics regressions."""
import datetime as dt
import unittest
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo
from custom_components.climatecentral.pricing import (
    CURRENT, MONTHLY, select_prices, live_costs, price_for_interval, unit_cost,
)

NOW=dt.datetime(2026,12,19,15,20,tzinfo=ZoneInfo("Europe/Stockholm"))


def state(value, **attrs):
    return NS(state=str(value),attributes={"unit_of_measurement":"SEK/kWh",**attrs},last_updated=NOW)


class Prices(unittest.TestCase):
    def test_primary_zero_negative_and_explicit_fallback(self):
        opts={"fallback_mode":"manual","manual_gross_price":2.5}
        for v in (0,-1.25,2.1):
            _,p,_=select_prices({CURRENT:state(v)},opts,NOW)
            self.assertEqual(p["value"],v)
            self.assertEqual(p["source"],CURRENT)
        _,p,_=select_prices({CURRENT:state("unavailable")},opts,NOW)
        self.assertEqual(p["value"],2.5)
        self.assertTrue(p["fallback"])
        _,p,_=select_prices({}, {},NOW)
        self.assertIsNone(p["value"])
        _,p,_=select_prices({CURRENT:state(5,vat_included=False)}, {},NOW)
        self.assertIsNone(p["value"])
        _,p,_=select_prices({CURRENT:state(5,calculated_at=(NOW-dt.timedelta(hours=3)).isoformat())}, {},NOW)
        self.assertIsNone(p["value"])

    def test_month_and_live_costs(self):
        cfg,p,m=select_prices({CURRENT:state(-2),MONTHLY:state(1.7,month="2026-12")},{},NOW)
        op=dict(watts=900,energy_month_kwh=30,mode="heat",fault_status="clear",compressor_est=True)
        result=dict(mode="heat",ts=NOW.timestamp(),reason="ready",compressor_est=True,gross_sensible_ratio=2,net_sensible_ratio=1.5)
        d=live_costs(cfg,p,m,op,result,30,{},NOW)
        self.assertAlmostEqual(d["lyfco_sek_h"],-1.8)
        self.assertEqual(d["direct_sek_h"],-3)
        self.assertEqual(d["thermal_sek_kwh"]["gross_sensible"],-1)
        self.assertAlmostEqual(d["thermal_sek_kwh"]["net_sensible"],-2/1.5)
        self.assertEqual(d["monthly_estimate_sek"],51)
        self.assertIsNone(unit_cost(1,0))
        self.assertIsNone(unit_cost(1,-1))
        self.assertIsNone(unit_cost(None,2))
        op["mode"]="cool"
        d=live_costs(cfg,p,m,op,result,30,{},NOW)
        self.assertIsNone(d["thermal_sek_kwh"]["gross_sensible"])
        result.update(mode="cool",gross_total_ratio=3,net_total_ratio=2)
        d=live_costs(cfg,p,m,op,result,30,{},NOW)
        self.assertAlmostEqual(d["thermal_sek_kwh"]["gross_total"],-2/3)
        _,_,m=select_prices({MONTHLY:state(3,month="2026-11")},{},NOW)
        self.assertIsNone(m)

    def test_interval_price_provenance(self):
        _,p,_=select_prices({CURRENT:state(0)}, {},NOW)
        a={"price":p}
        ts=NOW.timestamp()
        self.assertEqual(price_for_interval(a,a,ts,ts+60,NOW.tzinfo),0)
        self.assertIsNone(price_for_interval(a,a,ts,ts+3600,NOW.tzinfo))
        self.assertIsNone(price_for_interval(a,{},ts,ts+60,NOW.tzinfo))
        self.assertIsNone(price_for_interval(a,{"price":dict(p,value=2)},ts,ts+60,NOW.tzinfo))
