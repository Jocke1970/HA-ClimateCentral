"""Reproduce the installed b1 telemetry rejection and verify bounded b2 policy."""
import datetime as dt
import unittest
from types import SimpleNamespace as NS
from custom_components.climatecentral.freshness import age_limits
from custom_components.climatecentral.native import observe, reading
from custom_components.climatecentral.preview import operation_preview
from custom_components.climatecentral.pricing import live_costs, price_settings
from test_native import NOW, ENTITY, FAULT, SETTINGS, states

CONNECTION = {"status": "connected", "connected_since": 1}
CFG = dict(entity=ENTITY, fault_entity=FAULT, power_entity="sensor.power")


class FreshnessTests(unittest.TestCase):
    def test_reported_case_through_cost_engine(self):
        st = states(NOW)
        st["sensor.power"].state = "0.8602"
        st["sensor.power"].last_reported = NOW-dt.timedelta(seconds=270)
        st["sensor.inlet"].last_reported = NOW-dt.timedelta(seconds=503)
        st["sensor.inlet"].state = "17.1"
        st["sensor.outlet"].state = "39.9"
        st["sensor.outlet"].last_reported = NOW-dt.timedelta(seconds=18)
        sample, cfg, result = observe(st, ENTITY, FAULT, SETTINGS, NOW, CONNECTION)
        activity, op = operation_preview(st, CFG, NOW)
        self.assertEqual(activity, "above_threshold")
        self.assertEqual(op["watts"], sample["watts"])
        self.assertAlmostEqual(op["watts"], 860.2)
        self.assertEqual(result["reason"], "ready")
        self.assertEqual(sample["source_diagnostics"]["inlet"]["status"], "fresh")
        self.assertEqual(sample["source_diagnostics"]["inlet"]["max_age_seconds"], 600)
        costs = live_costs(price_settings({}), {"value":1.953274}, None, op, result, 39, {}, NOW)
        self.assertAlmostEqual(costs["lyfco_sek_h"], 1.6802062948)
        self.assertEqual(costs["efficiency_ratios"]["gross_sensible"], result["gross_sensible_ratio"])
        self.assertEqual(costs["efficiency_ratios"]["net_sensible"], result["net_sensible_ratio"])
        self.assertGreater(costs["thermal_sek_kwh"]["gross_sensible"],0)
        # Recovery still demands a separate 90-second reading.
        self.assertIsNone(reading(st,"sensor.power","power",NOW,90))

    def test_cutoffs_and_per_source_overrides(self):
        st=states(NOW)
        options={"power_max_age_seconds":300,"inlet_max_age_seconds":600,"outlet_max_age_seconds":120}
        for role, age in (("power",300),("inlet",600),("outlet",120)):
            st["sensor."+role].last_reported=NOW-dt.timedelta(seconds=age)
        sample,_,result=observe(st,ENTITY,FAULT,SETTINGS,NOW,CONNECTION,freshness=options)
        self.assertEqual(result["reason"],"ready")
        self.assertEqual(operation_preview(st,CFG,NOW,options)[1]["watts"],sample["watts"])
        future=NOW+dt.timedelta(seconds=1)
        sample,_,result=observe(st,ENTITY,FAULT,SETTINGS,future,CONNECTION,freshness=options)
        self.assertIsNone(sample["watts"])
        self.assertIsNone(sample["inlet"])
        self.assertIsNone(sample["outlet"])
        self.assertIsNone(operation_preview(st,CFG,future,options)[1]["watts"])
        self.assertIsNone(result["gross_sensible_ratio"])
        self.assertEqual(age_limits({"power_max_age_seconds":99999,"inlet_max_age_seconds":True})["power"],180)
        self.assertEqual(age_limits({"inlet_max_age_seconds":True})["inlet"],180)

    def test_not_faking_activity_or_missing_values(self):
        st=states(NOW)
        st["sensor.power"].state="0.0081"
        st["sensor.inlet"].last_reported=NOW-dt.timedelta(seconds=503)
        _,_,r=observe(st,ENTITY,FAULT,SETTINGS,NOW,CONNECTION)
        self.assertEqual(r["reason"],"inactive")
        for raw, unit, age in (("unavailable","W",1),("unknown","W",1),("nan","W",1),("800","V",1),("800","W",601),("800","W",-31),("101","kW",1)):
            st["sensor.power"]=NS(state=raw,attributes={"unit_of_measurement":unit},last_reported=NOW-dt.timedelta(seconds=age))
            sample,_,result=observe(st,ENTITY,FAULT,SETTINGS,NOW,CONNECTION)
            self.assertIsNone(sample["watts"])
            self.assertIsNone(operation_preview(st,CFG,NOW)[1]["watts"])
            self.assertIsNone(result["gross_sensible_ratio"])

    def test_last_reported_preferred_and_cooling_same_policy(self):
        st=states(NOW,"cool")
        st["sensor.power"].last_reported=NOW-dt.timedelta(seconds=270)
        st["sensor.power"].last_updated=NOW-dt.timedelta(seconds=1000)
        st["sensor.inlet"].last_reported=NOW-dt.timedelta(seconds=503)
        s,_,r=observe(st,ENTITY,FAULT,SETTINGS,NOW,CONNECTION)
        self.assertEqual(r["reason"],"ready")
        self.assertGreater(r["gross_sensible_ratio"],0)
        self.assertEqual(s["source_diagnostics"]["power"]["age_seconds"],270)
