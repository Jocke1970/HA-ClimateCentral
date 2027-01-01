"""Variable gross electricity prices and Python-only live economics."""

import datetime as dt
import re
from .performance_engine import bounded
from .native_economy import economy_settings

CURRENT = "sensor.energy_insights_current_gross_price"
MONTHLY = "sensor.energy_insights_monthly_gross_price"
MONTHLY_NET = "sensor.energy_insights_monthly_net_price"
REFERENCE = 1500
PRICE_KEYS = ("current_price_entity", "monthly_price_entity", "fallback_price_entity",
              "fallback_mode", "manual_gross_price", "price_contract", "reference_watts")
BASES = ("gross_sensible", "net_sensible", "gross_total", "net_total")


def price_settings(options):
    data = {"current_price_entity": CURRENT, "monthly_price_entity": MONTHLY,
            "fallback_mode": "none", "price_contract": "spot", "reference_watts": REFERENCE}
    data.update({k:v for k,v in options.items() if k in PRICE_KEYS})
    if data["fallback_mode"] not in ("none","sensor","manual") or data["price_contract"] not in ("spot","monthly"):
        raise ValueError("Invalid price mode")
    for key in ("current_price_entity","monthly_price_entity","fallback_price_entity"):
        if key in data and not re.fullmatch(r"sensor\.[a-z0-9_]+",str(data[key])):
            raise ValueError("Invalid price entity")
    if data["fallback_mode"]=="sensor" and not data.get("fallback_price_entity"):
        raise ValueError("Select fallback price sensor")
    if data["fallback_mode"]=="manual" and bounded(data.get("manual_gross_price"),-100,10000) is None:
        raise ValueError("Enter manual gross price")
    if bounded(data["reference_watts"],1,100000) is None:
        raise ValueError("Invalid reference power")
    return data


def _date(value):
    try:
        stamp=dt.datetime.fromisoformat(value)
        return stamp if stamp.tzinfo else None
    except (ValueError,TypeError):
        return None


def price_reading(states, entity, now, monthly=False, net=False):
    """Use source metadata where exposed; reject stale or wrong-month evidence."""
    state=states.get(entity)
    if state is None:
        return None
    attrs=state.attributes
    stamp=getattr(state,"last_reported",None) or getattr(state,"last_updated",None)
    current_month=now.strftime("%Y-%m")
    if attrs.get("month",current_month)!=current_month or attrs.get("status") in ("incomplete","unavailable","error"):
        return None
    if not net and attrs.get("vat_included") is False:
        return None
    as_of=_date(attrs.get("calculated_at")) or stamp
    if as_of is None or not -30 <= (now-as_of).total_seconds() <= (172800 if monthly else 7200):
        return None
    # Spot source evidence can lag behind a freshly updated wrapper.
    raw_as_of=_date(attrs.get("as_of"))
    if not monthly and attrs.get("price_basis")=="spot" and raw_as_of and not -30 <= (now-raw_as_of).total_seconds() <= 7200:
        return None
    if monthly and not attrs.get("month") and as_of.astimezone(now.tzinfo).strftime("%Y-%m")!=current_month:
        return None
    v=bounded(state.state,-10000000,10000000)
    factor={"sek/kwh":1,"kr/kwh":1,"öre/kwh":.01,"sek/mwh":.001,"kr/mwh":.001}.get(
        str(attrs.get("unit_of_measurement") or "").lower().replace(" ",""))
    v=bounded(v*factor,-100,10000) if v is not None and factor is not None else None
    if v is None:
        return None
    return {"value":v,"source":entity,"timestamp":as_of.timestamp(),"month":current_month,
            "price_basis":attrs.get("price_basis"),"estimated":attrs.get("status")=="estimated",
            "source_as_of":raw_as_of.timestamp() if raw_as_of else None,
            "tariff_versions":attrs.get("tariff_versions"),"transfer_rate":attrs.get("transfer_rate"),
            "revision":attrs.get("revision"),"interval_policy":"quarter_v1",
            "basis":"variable_net" if net else "variable_gross"}


def select_prices(states, options, now):
    cfg=price_settings(options)
    current=price_reading(states,cfg["current_price_entity"],now)
    if current is None:
        if cfg["fallback_mode"]=="sensor":
            current=price_reading(states,cfg["fallback_price_entity"],now)
            if current: current["fallback"]=True
        elif cfg["fallback_mode"]=="manual":
            current={"value":float(cfg["manual_gross_price"]),"source":"manual","timestamp":now.timestamp(),
                     "month":now.strftime("%Y-%m"),"basis":"variable_gross","estimated":True,"fallback":True}
    if current is None:
        current={"value":None,"source":None,"timestamp":None,"month":now.strftime("%Y-%m"),"basis":"variable_gross","estimated":True}
    source_contract={"spot":"spot","fixed":"monthly","monthly_variable":"monthly","monthly_average_spot":"monthly"}.get(current.get("price_basis"))
    current["contract"]=source_contract or cfg["price_contract"]
    current["configured_contract"]=cfg["price_contract"]
    current["contract_mismatch"]=source_contract is not None and source_contract!=cfg["price_contract"]
    current["interval_policy"]="quarter_v1"
    monthly=price_reading(states,cfg["monthly_price_entity"],now,monthly=True)
    if monthly is None and cfg["price_contract"]=="monthly" and current.get("source")=="manual":
        monthly=dict(current,estimated=True)
    return cfg,current,monthly


def unit_cost(price, ratio):
    ratio=bounded(ratio,0,100000)
    return price/ratio if price is not None and ratio is not None and ratio>0 else None


def live_costs(cfg, current, monthly, operation, result, gas_price, gas_settings, now):
    price=current["value"]
    watts=bounded(operation.get("watts"),0,100000)
    energy=bounded(operation.get("energy_month_kwh"),0,1e12)
    mode=operation.get("mode")
    ratios={}
    if (result and mode==result.get("mode") and mode in ("heat","cool")
            and result.get("reason")=="ready" and result.get("compressor_est") is True
            and operation.get("fault_status")=="clear" and operation.get("compressor_est") is True
            and bounded(result.get("ts"),now.timestamp()-150,now.timestamp()+30) is not None):
        ratios={key:result.get(key+"_ratio") for key in (BASES if mode=="cool" else BASES[:2])}
    ratios={key:bounded(ratios.get(key),-100000,100000) for key in BASES}
    costs={key:unit_cost(price,ratios.get(key)) for key in BASES}
    gas=None
    gas_price=bounded(gas_price,0,10000)
    if gas_price is not None and price is not None:
        e=economy_settings(gas_settings)
        output=e["gas_output_w"]
        useful=output-e["gas_vent_loss_w"]
        gas=(output/1000/(e["gas_efficiency_pct"]/100)/12.8*gas_price + e["gas_fan_w"]/1000*price)/(useful/1000)
    return {"calculated_at":now.timestamp(),"mode":mode,"price":current,"monthly_price":monthly,
            "reference_watts":cfg["reference_watts"],"estimated":True,
            "lyfco_sek_h":watts/1000*price if watts is not None and price is not None else None,
            "direct_sek_h":float(cfg["reference_watts"])/1000*price if price is not None else None,
            "direct_sek_kwh":price,"gas_sek_kwh":gas,"gas_sek_kg":gas_price,
            "thermal_sek_kwh":costs,"efficiency_ratios":ratios,"monthly_kwh":energy,
            "month":now.strftime("%Y-%m"),"contract":current.get("contract",cfg["price_contract"]),
            "monthly_estimate_sek":energy*monthly["value"] if monthly is not None and energy is not None else None}


def price_for_interval(left,right,ta,tb,zone):
    """Price only observed, stable intervals. Preserve DEV12 hour-policy replay."""
    a,b=left.get("price"),right.get("price")
    if not isinstance(a,dict) or not isinstance(b,dict) or a.get("basis")!="variable_gross" or b.get("basis")!="variable_gross":
        return None
    if a.get("source")!=b.get("source") or a.get("contract")!=b.get("contract"):
        return None
    if not a.get("source") or b.get("value") is None or a.get("value")!=b.get("value"):
        return None
    policy=a.get("interval_policy","hour_v0")
    if policy!=b.get("interval_policy","hour_v0") or policy not in ("hour_v0","quarter_v1"):
        return None
    if policy=="quarter_v1" and any(a.get(k)!=b.get(k) for k in ("price_basis","tariff_versions","transfer_rate","fallback")):
        return None
    # No validity interval is exposed by EnergyInsights. An observation
    # cannot prove the price on both sides of a boundary, so omit the
    # crossing interval; never allocate the right-hand price backwards.
    x=dt.datetime.fromtimestamp(ta,zone)
    y=dt.datetime.fromtimestamp(tb,zone)
    if (x.date(),x.hour,x.utcoffset())!=(y.date(),y.hour,y.utcoffset()):
        return None
    if policy=="quarter_v1":
        if x.minute//15!=y.minute//15:
            return None
        if a.get("month")!=x.strftime("%Y-%m") or b.get("month")!=y.strftime("%Y-%m"):
            return None
        if not all(bounded(p.get("timestamp"),t-7200,t+30) is not None for p,t in ((a,ta),(b,tb))):
            return None
    return bounded(a.get("value"),-100,10000)


def matched_month(periods, month, contract):
    """Distinguish matched meter estimate from extrapolated monthly average."""
    report=(periods or {}).get("month") or {}
    if report.get("start","")[:7]!=month:
        return None
    row=report.get("total") or {}
    seconds=row.get("meter_seconds",0)
    priced=row.get("priced_meter_seconds",0)
    return {"month":month,"contract":contract,"cost_sek":row.get("meter_cost_sek"),
            "energy_kwh":row.get("priced_meter_kwh"),"observed_energy_kwh":row.get("electricity_kwh"),
            "matched_seconds":priced,"observed_seconds":seconds,
            "coverage_percent":100*priced/seconds if seconds>0 else None,
            "kind":"matched_observed_estimate"}

def month_key(value):
    if not isinstance(value,str) or not re.fullmatch(r"\d{4}-\d{2}",value):
        raise ValueError("Invalid archive month")
    dt.date.fromisoformat(value+"-01")
    return value


def advance_months(months, active, data):
    """Pure transition. Preserve paired energy/price estimates and matched costs separately."""
    month=month_key(data["month"])
    if active and month<active:
        return months,active
    new=dict(months)
    old=months.get(month,{})
    stamp=bounded(data.get("calculated_at"),0,1e11)
    if stamp is None:
        return months,active
    if stamp < max(old.get(k,0) for k in ("observed_at","matched_observed_at","price_observed_at")):
        return months,active
    price=data.get("monthly_price")
    row=dict(old)
    if price is not None and price.get("month")==month and bounded(price.get("value"),-100,10000) is not None:
        energy=bounded(data.get("monthly_kwh"),0,1e12)
        rate=price["value"]
        # The price may change while the device's energy counter is unavailable.
        # Keep the new rate separately; never pair it with an invented counter.
        last_price={"value":rate,"source":price.get("source"),"revision":price.get("revision"),
                    "estimated":price.get("estimated")}
        if row.get("last_price")!=last_price:
            row["last_price"]=last_price
            row["price_observed_at"]=stamp
        if energy is not None or not old:
            pair={"month":month,"price":rate,"source":price.get("source"),"energy_kwh":energy,
                  "cost_sek":energy*rate if energy is not None else None,"kind":"last_observed_estimate"}
            if any(row.get(k)!=v for k,v in pair.items()) or "observed_at" not in row:
                row.update(pair,observed_at=stamp)
    matched=data.get("monthly_matched")
    if matched and matched.get("month")==month and matched.get("matched_seconds",0)>0:
        if row.get("matched")!=matched:
            row["matched"]=matched
            row["matched_observed_at"]=stamp
    if row:
        new[month]=row
    # Advance even if no valid new-month price exists. A subsequent clock
    # rollback or stale sensor cannot reopen the previous month.
    return new,month
