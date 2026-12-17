import datetime as dt
import tempfile
import unittest
from pathlib import Path
from test_native import NOW, ZONE, ENTITY, SETTINGS, record, states, FAULT
from custom_components.climatecentral.native import aggregate, append, filter_report, validate_settings, observe
from custom_components.climatecentral.native_diagnostics import Diagnostics
from custom_components.climatecentral.handover import preflight
from custom_components.climatecentral.native_economy import bucket,add,summarize


def sample(i,watts=800,outlet=40,internal=24,action="heating",epoch=1,session="a"*32):
    row=record(NOW+dt.timedelta(seconds=60*i),i+1,session=session,epoch=epoch)
    row["sample"].update(watts=watts,outlet=outlet,internal=internal,action=action)
    return row


class DiagnosticsTests(unittest.TestCase):
    def test_inferred_candidate_recovery_and_exclusion(self):
        rows=[sample(0),sample(1),sample(2,outlet=30,internal=21),sample(3,outlet=26,internal=20),
              sample(4),sample(5),sample(6)]
        tracker=Diagnostics()
        d=[tracker.observe(row) for row in rows]
        self.assertEqual(d[2]["defrost_status"],"suspected")
        self.assertTrue(d[4]["exclude_thermal"])
        self.assertEqual(d[5]["defrost_event"]["kind"],"suspected")
        self.assertEqual(d[5]["defrost_event"]["seconds"],240)
        self.assertFalse(d[6]["exclude_thermal"])
        with tempfile.TemporaryDirectory() as td:
            for row in rows: append(Path(td),row,dt.datetime.fromisoformat(row["timestamp"]).astimezone(ZONE))
            r=aggregate(td,ENTITY,NOW.date(),"month",ZONE,NOW+dt.timedelta(seconds=365))["total"]
            self.assertEqual(r["defrost"]["suspected"],1)
            self.assertEqual(r["meter_seconds"],360)
            self.assertEqual(r["heat"]["gross_sensible"]["seconds"],60)

    def test_reported_requires_observed_start_and_end(self):
        t=Diagnostics()
        rows=[sample(0,action="defrosting"),sample(1,action="defrosting"),sample(2),sample(3,action="defrosting"),sample(4,action="defrosting"),sample(5)]
        d=[t.observe(row) for row in rows]
        self.assertIsNone(d[2]["defrost_event"])
        self.assertEqual(d[5]["defrost_event"]["kind"],"reported")
        self.assertEqual(d[5]["defrost_event"]["seconds"],120)
        self.assertAlmostEqual(d[5]["defrost_event"]["electricity_kwh"],800*120/3600000)

    def test_disconnect_aborts_candidate_and_cycle(self):
        t=Diagnostics()
        rows=[sample(0,watts=20),sample(1),sample(2,outlet=29,internal=20),sample(3,epoch=2),sample(4,watts=20,epoch=2)]
        d=[t.observe(row) for row in rows]
        self.assertTrue(d[1]["cycle_started"])
        self.assertTrue(d[2]["exclude_thermal"])
        self.assertIsNone(d[4]["cycle_completed"])
        self.assertIsNone(d[4]["defrost_event"])
        self.assertFalse(d[3]["exclude_thermal"])
        t=Diagnostics()
        d=[t.observe(row) for row in (sample(0,watts=20),sample(1),sample(2),sample(3,watts=20))]
        self.assertEqual(d[-1]["cycle_completed"]["seconds"],120)

    def test_filter_reset_replays_only_observed_fan(self):
        with tempfile.TemporaryDirectory() as td:
            rows=[sample(0),sample(1),sample(2,epoch=2),sample(3,epoch=2),sample(4,watts=3,epoch=2)]
            for row in rows: append(td,row,dt.datetime.fromisoformat(row["timestamp"]).astimezone(ZONE))
            old={p.name:p.read_bytes() for p in Path(td).iterdir()}
            r=filter_report(td,ENTITY,NOW.timestamp()+30,100,NOW+dt.timedelta(seconds=250))
            self.assertEqual(r["seconds"],90)
            self.assertEqual(r["observed_seconds"],150)
            self.assertEqual(old,{p.name:p.read_bytes() for p in Path(td).iterdir()})


class EconomyTests(unittest.TestCase):
    def test_separate_price_coverage_and_no_negative_fuel(self):
        values=bucket()
        add(values,60,1,.4,{"price_sek_kwh":2},{})
        self.assertEqual(summarize(values)["direct_saving"],1.2)
        self.assertIsNone(values["gas_saving"])
        config={"economy":{"gas_output_w":1500,"gas_vent_loss_w":300,"gas_efficiency_pct":80,"gas_fan_w":10.5}}
        add(values,60,-.1,.4,{"price_sek_kwh":2,"gas_price_sek_kg":30},config)
        self.assertEqual(values["gas_kg"],0)
        self.assertEqual(summarize(values)["gas_saving"],-.8)
        self.assertEqual(values["direct_seconds"],120)
        self.assertEqual(values["gas_seconds"],60)

    def test_replay_historical_price_and_gas_model(self):
        with tempfile.TemporaryDirectory() as td:
            rows=[sample(0),sample(1),sample(2)]
            for i,row in enumerate(rows):
                row["sample"].update(price_sek_kwh=1 if i==0 else 2,gas_price_sek_kg=30 if i==0 else None)
                append(td,row,dt.datetime.fromisoformat(row["timestamp"]).astimezone(ZONE))
            r=aggregate(td,ENTITY,NOW.date(),"month",ZONE,NOW+dt.timedelta(seconds=130))["total"]
            net=r["economy"]["net_sensible"]
            self.assertEqual(net["direct_seconds"],120)
            self.assertEqual(net["gas_seconds"],60)
            self.assertAlmostEqual(net["direct_climate_cost"],800/60000*3)
            self.assertGreater(net["gas_kg"],0)
            self.assertEqual(r["heat"]["net_sensible"]["seconds"],120)

    def test_missing_prices_and_settings_validation(self):
        settings=validate_settings(dict(SETTINGS,sources=dict(SETTINGS["sources"],electricity_price="sensor.price",gas_price="input_number.gas")))
        from types import SimpleNamespace as NS
        st=states(NOW)
        st["sensor.price"]=NS(state="200",attributes={"unit_of_measurement":"öre/kWh"},last_reported=NOW)
        st["input_number.gas"]=NS(state="30",attributes={})
        s,_,_=observe(st,ENTITY,FAULT,settings,NOW,{"status":"connected","connected_since":1},"°C")
        self.assertEqual(s["price_sek_kwh"],2)
        self.assertEqual(s["gas_price_sek_kg"],30)
        st.pop("sensor.price")
        s,_,_=observe(st,ENTITY,FAULT,settings,NOW,{"status":"connected","connected_since":1},"°C")
        self.assertIsNone(s["price_sek_kwh"])
        with self.assertRaises(ValueError):validate_settings({"economy":{"gas_vent_loss_w":1500}})


class HandoverTests(unittest.TestCase):
    def test_read_only_and_overdue_timer_never_replay(self):
        source={"scheduler_status":"valid","scheduler":{"timer":{"id":"a","at":NOW.timestamp()-1},"rules":[],"schedule_enabled":True}}
        report=preflight(source,{"generation":"example"},["climatecentral_scheduler"],NOW.timestamp(),ZONE)
        self.assertFalse(report["control_enabled"])
        self.assertFalse(report["activation_supported"])
        self.assertEqual(report["timer"]["status"],"expired_do_not_replay")
        self.assertIn("legacy_scheduler_active",report["blockers"])
        self.assertIn("final_quiescent_verification_required",report["blockers"])
