import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo
from custom_components.climatecentral.native import validate_settings, observe, append, aggregate, import_settings
from custom_components.climatecentral.staging import stage

ZONE=ZoneInfo("Europe/Stockholm")
NOW=dt.datetime(2026,12,17,18,tzinfo=dt.timezone.utc)
ENTITY="climate.lyfco_12k_duo"
FAULT="binary_sensor.problem"
SETTINGS=validate_settings({"sources":{"power":"sensor.power","inlet":"sensor.inlet","outlet":"sensor.outlet","room":"sensor.room","outdoor":"sensor.outdoor"},"model":"measured","hose":"single_hose",
    "heat_supply":{"low":340,"high":375},"heat_exhaust":{"low":230,"high":340},"cool_supply":{"low":300,"high":350},"cool_exhaust":{"low":200,"high":250}})


def states(now,mode="heat",fault="off",stale=False):
    def st(value,unit=None):
        return NS(state=str(value),attributes={"unit_of_measurement":unit},last_reported=now-dt.timedelta(seconds=181 if stale else 0))
    return {ENTITY:NS(state=mode,attributes={"fan_mode":"low","hvac_action":"heating" if mode=="heat" else "cooling"}),FAULT:st(fault),
            "sensor.power":st(.8,"kW"),"sensor.inlet":st(20,"°C"),"sensor.outlet":st(40 if mode=="heat" else 10,"°C"),
            "sensor.room":st(68,"°F"),"sensor.outdoor":st(0 if mode=="heat" else 30,"°C")}


def record(now,seq,mode="heat",session="a"*32,epoch=1,settings=SETTINGS):
    s,c,r=observe(states(now,mode),ENTITY,FAULT,settings,now,{"status":"connected" if mode!="unavailable" else "disconnected","connected_since":epoch})
    return {"schema":1,"target":ENTITY,"timestamp":now.isoformat(),"seq":seq,"session":session,"sample":s,"config":c,"result":r,"activity_threshold":300}


class NativeTests(unittest.TestCase):
    def test_strict_settings_and_no_invented_calibration(self):
        for value in ({"sources":{"power":"climate.wrong"}},{"heat_supply":{"low":-1}},{"heat_threshold":0},{"hose":"bad"},{"oops":2},{"sources":{"power":"sensor.x","inlet":"sensor.x"}}):
            with self.assertRaises(ValueError): validate_settings(value)
        self.assertIsNone(validate_settings({})["heat_supply"]["low"])
        self.assertEqual(validate_settings({"heat_supply":{"low":0}})["heat_supply"]["low"],None)

    def test_raw_direct_sources_and_offline(self):
        s,c,r=observe(states(NOW),ENTITY,FAULT,SETTINGS,NOW,{"status":"connected","connected_since":1})
        self.assertEqual(s["room"],20)
        self.assertEqual(s["watts"],800)
        self.assertAlmostEqual(r["gross_sensible_w"],2278)
        self.assertAlmostEqual(r["net_sensible_w"],737)
        s,c,r=observe(states(NOW,"unavailable"),ENTITY,FAULT,SETTINGS,NOW,{"status":"disconnected"})
        self.assertEqual(s["watts"],800)
        self.assertIsNone(r["gross_sensible_ratio"])
        self.assertIsNone(r["net_sensible_ratio"])
        s,c,r=observe(states(NOW,stale=True),ENTITY,FAULT,SETTINGS,NOW,{"status":"connected","connected_since":1})
        self.assertIsNone(s["watts"])
        self.assertIsNone(r["gross_sensible_w"])

    def test_replay_session_gaps_and_offline_meter(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            # One matched heat interval, one offline meter interval, one matched cool interval.
            rows=[record(NOW,1),record(NOW+dt.timedelta(seconds=60),2),
                  record(NOW+dt.timedelta(seconds=120),3,"unavailable"),record(NOW+dt.timedelta(seconds=180),4,"unavailable"),
                  record(NOW+dt.timedelta(seconds=240),5,"cool",epoch=2),record(NOW+dt.timedelta(seconds=300),6,"cool",epoch=2),
                  record(NOW+dt.timedelta(seconds=360),1,"cool",session="b"*32,epoch=2),
                  record(NOW+dt.timedelta(seconds=480),2,"cool",session="b"*32,epoch=2)]
            for row in rows: append(p,row,dt.datetime.fromisoformat(row["timestamp"]).astimezone(ZONE))
            old={x.name:x.read_bytes() for x in p.iterdir()}
            r=aggregate(p,ENTITY,NOW.date(),"month",ZONE,NOW+dt.timedelta(seconds=500))
            self.assertEqual(r["total"]["observed_seconds"],300)
            self.assertEqual(r["total"]["meter_seconds"],300)
            self.assertAlmostEqual(r["total"]["electricity_kwh"],800*300/3600000)
            self.assertEqual(r["total"]["heat"]["gross_sensible"]["seconds"],60)
            self.assertEqual(r["total"]["cool"]["gross_sensible"]["seconds"],60)
            self.assertEqual(r["total"]["cool"]["gross_total"]["ratio"],None)
            self.assertEqual(old,{x.name:x.read_bytes() for x in p.iterdir()})

    def test_dev12_matched_gross_price_separate_from_legacy(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            for i in range(4):
                now=NOW+dt.timedelta(minutes=i)
                r=record(now,i+1)
                r["sample"]["price_sek_kwh"]=2
                if i>=2:
                    r["sample"]["price"]=dict(value=-1,source="sensor.energy_insights_current_gross_price",contract="spot",basis="variable_gross")
                    r["sample"]["price_sek_kwh"]=-1
                append(p,r,now.astimezone(ZONE))
            total=aggregate(p,ENTITY,NOW.date(),"month",ZONE,NOW+dt.timedelta(minutes=4))["total"]
            self.assertEqual(total["priced_meter_seconds"],60)
            self.assertAlmostEqual(total["meter_cost_sek"],-800/60000)
            self.assertEqual(total["economy"]["gross_sensible"]["direct_seconds"],60)
            self.assertEqual(total["economy_gross"]["gross_sensible"]["direct_seconds"],60)
            self.assertAlmostEqual(total["heat"]["gross_sensible"]["cost_per_thermal_kwh"],-800/2278)

    def test_midnight_and_changed_connection_epoch(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td); midnight=dt.datetime(2026,12,18,tzinfo=ZONE)
            for i,offset in enumerate((-30,30,90),1):
                now=midnight+dt.timedelta(seconds=offset)
                append(p,record(now,i,epoch=1 if i<=2 else 2),now)
            r=aggregate(p,ENTITY,midnight.date(),"week",ZONE,midnight+dt.timedelta(seconds=100))
            self.assertEqual(r["days"]["2026-12-17"]["heat"]["gross_sensible"]["seconds"],30)
            self.assertEqual(r["days"]["2026-12-18"]["heat"]["gross_sensible"]["seconds"],30)

    def test_import_verified_snapshot_only(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); legacy=root/"packages/lyfco_12k_duo"; legacy.mkdir(parents=True)
            (legacy/"lyfco_12k_duo_telemetry_2026-12.csv").write_text("timestamp,mode\n")
            helpers={"input_select.climatecentral_lyfco_airflow_model":{"state":"measured"},"input_select.climatecentral_lyfco_hose_mode":{"state":"single_hose"},
                     "input_number.climatecentral_lyfco_supply_low":{"state":"340"},"input_number.climatecentral_lyfco_supply_high":{"state":"375"}}
            result=stage(root,"entry",ENTITY,True,helpers)
            gen=root/".storage/climatecentral_migration/entry"/result["generation"]
            settings=import_settings(gen,ENTITY,{},NOW.timestamp())
            self.assertEqual(settings["heat_supply"],{"low":340,"high":375})
            self.assertEqual(settings["sources"]["inlet"],"sensor.lyfco_12k_insugsluft")
            (gen/"legacy_state_snapshot.json").write_text("{}")
            with self.assertRaises(ValueError): import_settings(gen,ENTITY,{},NOW.timestamp())
