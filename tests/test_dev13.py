"""Quarter price, month archive, and explicit migration ownership regressions."""
import csv
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo
from custom_components.climatecentral.pricing import price_for_interval, advance_months, matched_month, select_prices, CURRENT
from types import SimpleNamespace as NS
from custom_components.climatecentral.economy_history import linked_report, history_settings
from custom_components.climatecentral.native import native_directory, append
from custom_components.climatecentral.staging import stage
from custom_components.climatecentral.preview import operation_preview
from test_native import record, ENTITY

Z=ZoneInfo("Europe/Stockholm")
NOW=dt.datetime(2026,12,19,15,12,tzinfo=Z)

def price(t,value=2,**extra):
    return {"price":dict(value=value,source="sensor.energy_insights_current_gross_price",
                         contract="spot",basis="variable_gross",interval_policy="quarter_v1",
                         timestamp=t.timestamp(),month=t.strftime("%Y-%m"),**extra)}


class Dev13(unittest.TestCase):
    def test_quarter_price_missing_and_source_change(self):
        for start, duration, expected in ((NOW,60,2),(NOW.replace(minute=14),60,None),
                                          (NOW.replace(minute=29),60,None),(NOW.replace(minute=44),60,None),
                                          (NOW.replace(minute=59),60,None)):
            end=start+dt.timedelta(seconds=duration)
            self.assertEqual(price_for_interval(price(start),price(end),start.timestamp(),end.timestamp(),Z),expected)
        end=NOW+dt.timedelta(seconds=60)
        self.assertIsNone(price_for_interval(price(NOW),price(end,3),NOW.timestamp(),end.timestamp(),Z))
        self.assertIsNone(price_for_interval(price(NOW,transfer_rate="a"),price(end,transfer_rate="b"),NOW.timestamp(),end.timestamp(),Z))
        self.assertEqual(price_for_interval(price(NOW,-1),price(end,-1),NOW.timestamp(),end.timestamp(),Z),-1)
        self.assertEqual(price_for_interval(price(NOW,0),price(end,0),NOW.timestamp(),end.timestamp(),Z),0)
        # Repeated local wall time during DST fall-back is still a different interval.
        a=dt.datetime(2026,10,25,2,14,tzinfo=Z,fold=0)
        b=dt.datetime(2026,10,25,2,14,tzinfo=Z,fold=1)
        self.assertIsNone(price_for_interval(price(a),price(b),a.timestamp(),b.timestamp(),Z))
        # Historic DEV12 hour-policy replay stays intact.
        a=NOW.replace(minute=14);b=a+dt.timedelta(minutes=1)
        left,right=price(a),price(b)
        for p in (left,right): del p["price"]["interval_policy"]
        self.assertEqual(price_for_interval(left,right,a.timestamp(),b.timestamp(),Z),2)

    def test_source_contract_is_authoritative_when_known(self):
        state=NS(state="2.35",attributes={"unit_of_measurement":"SEK/kWh","price_basis":"monthly_variable"},last_updated=NOW)
        _,current,_=select_prices({CURRENT:state},{"price_contract":"spot"},NOW)
        self.assertEqual(current["contract"],"monthly")
        self.assertTrue(current["contract_mismatch"])
        self.assertEqual(current["value"],2.35)

    def test_month_archive_revisions_gap_and_clock_rollback(self):
        def data(month,stamp,rate,energy):
            return {"month":month,"calculated_at":stamp,"monthly_kwh":energy,
                    "monthly_price":None if rate is None else {"month":month,"value":rate,"source":"sensor.monthly"}}
        months,active=advance_months({},None,data("2026-12",100,2,20))
        self.assertEqual(months["2026-12"]["cost_sek"],40)
        months,active=advance_months(months,active,data("2026-12",200,3,20))
        self.assertEqual(months["2026-12"]["cost_sek"],60)
        months,active=advance_months(months,active,data("2026-12",300,-1,None))
        self.assertEqual(months["2026-12"]["cost_sek"],60)
        self.assertEqual(months["2026-12"]["last_price"]["value"],-1)
        old=months.copy()
        months,active=advance_months(months,active,data("2027-01",400,None,None))
        self.assertEqual(active,"2027-01")
        self.assertEqual(months,old)
        # Even when no January price exists, never reopen December.
        months,active=advance_months(months,active,data("2026-12",500,99,20))
        self.assertEqual(months,old)
        months,active=advance_months(months,active,data("2027-01",600,0,10))
        self.assertEqual(months["2027-01"]["cost_sek"],0)
        self.assertEqual(months["2026-12"],old["2026-12"])

    def test_meter_month_boundary_does_not_reuse_old_counter(self):
        now=dt.datetime(2027,1,1,0,1,tzinfo=Z)
        st=NS(state="30",attributes={"unit_of_measurement":"kWh"},last_updated=now-dt.timedelta(minutes=2))
        cfg={"entity":ENTITY,"fault_entity":"binary_sensor.problem","energy_monthly_entity":"sensor.counter"}
        _,result=operation_preview({"sensor.counter":st},cfg,now)
        self.assertIsNone(result["energy_month_kwh"])
        st.last_updated=now
        st.state="0"
        _,result=operation_preview({"sensor.counter":st},cfg,now)
        self.assertEqual(result["energy_month_kwh"],0)

    def test_month_matched_is_not_monthly_rate_estimate(self):
        periods={"month":{"start":"2026-12-01","total":{"meter_seconds":120,"priced_meter_seconds":60,
                 "meter_cost_sek":-1,"priced_meter_kwh":.1,"electricity_kwh":.2}}}
        matched=matched_month(periods,"2026-12","spot")
        self.assertEqual(matched["coverage_percent"],50)
        self.assertEqual(matched["cost_sek"],-1)
        self.assertIsNone(matched_month(periods,"2027-01","spot"))

    def test_linked_history_partition_and_immutable_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); directory=root/"packages/lyfco_12k_duo";directory.mkdir(parents=True)
            file=directory/"lyfco_12k_duo_telemetry_2026-12.csv"
            with file.open("w",newline="") as stream:
                w=csv.writer(stream);w.writerow(["timestamp","mode","fan","watts","heat_w","spot_sek_kwh","gas_sek_kwh_heat"])
                for seconds in (0,60,120):
                    w.writerow([(NOW+dt.timedelta(seconds=seconds)).isoformat(),"heat","low",800,2000,2,3])
            generation=stage(root,"entry",ENTITY,True)["generation"]
            native_dir=native_directory(root,"entry")
            for i,seconds in enumerate((0,60,120),1):
                stamp=NOW+dt.timedelta(seconds=seconds)
                r=record(stamp,i)
                r["sample"].update(price=price(stamp,-1)["price"],price_sek_kwh=-1)
                append(native_dir,r,stamp)
            cutover=NOW+dt.timedelta(seconds=60)
            opts={"history_generation":generation,"history_cutover":cutover.isoformat()}
            # Change the live file: staged data remains authoritative for the link.
            file.write_text("changed")
            report=linked_report(root,"entry",ENTITY,opts,Z,NOW+dt.timedelta(minutes=3))
            total=report["periods"]["month"]["total"]
            self.assertEqual(total["observed_seconds"],120)
            self.assertAlmostEqual(total["electricity_kwh"],800*120/3600000)
            self.assertAlmostEqual(total["legacy"]["cost_sek"],800*60/3600000*2)
            self.assertAlmostEqual(total["native"]["cost_sek"],-800*60/3600000)
            self.assertIsNone(total["combined_cost_sek"])
            self.assertEqual(file.read_text(),"changed")
            snapshot=root/".storage/climatecentral_migration/entry"/generation/"packages/lyfco_12k_duo"/file.name
            snapshot.write_text("tampered")
            with self.assertRaises(ValueError): linked_report(root,"entry",ENTITY,opts,Z,NOW+dt.timedelta(minutes=3))
            with self.assertRaises(ValueError): history_settings({"history_generation":generation,"history_cutover":"2026-12-19T15:00:00"})
