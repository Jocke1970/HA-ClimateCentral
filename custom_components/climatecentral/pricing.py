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
    current["contract"]=cfg["price_contract"]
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
            "thermal_sek_kwh":costs,"monthly_kwh":energy,
            "month":now.strftime("%Y-%m"),"contract":cfg["price_contract"],
            "monthly_estimate_sek":energy*monthly["value"] if monthly is not None and energy is not None else None}


def price_for_interval(left,right,ta,tb,zone):
    """New gross observations only. Do not span a tariff hour/month or switch sources."""
    a,b=left.get("price"),right.get("price")
    if not isinstance(a,dict) or not isinstance(b,dict) or a.get("basis")!="variable_gross" or b.get("basis")!="variable_gross":
        return None
    if a.get("source")!=b.get("source") or a.get("contract")!=b.get("contract"):
        return None
    if not a.get("source") or b.get("value") is None or a.get("value")!=b.get("value"):
        return None
    # Crossing an hour may cross a spot or network tariff window. Skip the
    # boundary interval rather than applying a newly observed rate backward.
    x=dt.datetime.fromtimestamp(ta,zone)
    y=dt.datetime.fromtimestamp(tb,zone)
    if (x.date(),x.hour,x.utcoffset())!=(y.date(),y.hour,y.utcoffset()):
        return None
    return bounded(a.get("value"),-100,10000)
