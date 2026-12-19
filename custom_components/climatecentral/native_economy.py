"""Matched variable-cost estimates. Historical raw prices are never repriced implicitly."""
from .performance_engine import bounded


def economy_settings(value):
    if not isinstance(value,dict) or set(value)-{"gas_price_sek_kg","gas_efficiency_pct","gas_vent_loss_w","gas_output_w","gas_fan_w"}:
        raise ValueError("Invalid economy settings")
    result={}
    for key,default,lo,hi in (
        ("gas_price_sek_kg",None,0,10000),("gas_efficiency_pct",100,1,100),
        ("gas_vent_loss_w",0,0,20000),("gas_output_w",1500,100,20000),("gas_fan_w",10.5,0,1000)):
        v=value.get(key,default)
        if v is None and key=="gas_price_sek_kg":
            result[key]=None;continue
        n=bounded(v,lo,hi)
        if n is None:
            raise ValueError("Invalid "+key)
        result[key]=n
    if result["gas_vent_loss_w"]>=result["gas_output_w"]:
        raise ValueError("Gas ventilation loss must be smaller than output")
    return result


def bucket():
    return {"direct_seconds":0.0,"direct_heat_kwh":0.0,"direct_climate_cost":0.0,"direct_cost":0.0,
            "gas_seconds":0.0,"gas_heat_kwh":0.0,"gas_climate_cost":0.0,"gas_cost":0.0,"gas_kg":0.0,"gas_fan_kwh":0.0}


def add(values,seconds,heat_kwh,electricity_kwh,sample,config):
    price=bounded(sample.get("price_sek_kwh"),-100,10000)
    if price is None:
        return
    # Signed delivered heat remains in thermal history; negative useful output
    # cannot be replaced by negative fuel consumption. Compare zero replacement.
    useful=max(0.0,heat_kwh)
    actual=electricity_kwh*price
    values["direct_seconds"]+=seconds
    values["direct_heat_kwh"]+=useful
    values["direct_climate_cost"]+=actual
    values["direct_cost"]+=useful*price
    gas=bounded(sample.get("gas_price_sek_kg"),0,10000)
    econ=config.get("economy")
    if gas is None or econ is None:
        return
    econ=economy_settings(econ)
    output=econ["gas_output_w"]
    vent=econ["gas_vent_loss_w"]
    hours=useful*1000/(output-vent)
    kg=hours*output/1000/(econ["gas_efficiency_pct"]/100)/12.8
    fan=hours*econ["gas_fan_w"]/1000
    values["gas_seconds"]+=seconds
    values["gas_heat_kwh"]+=useful
    values["gas_climate_cost"]+=actual
    values["gas_cost"]+=kg*gas+fan*price
    values["gas_kg"]+=kg
    values["gas_fan_kwh"]+=fan


def summarize(row):
    row["direct_saving"]=row["direct_cost"]-row["direct_climate_cost"] if row["direct_seconds"] else None
    row["gas_saving"]=row["gas_cost"]-row["gas_climate_cost"] if row["gas_seconds"] else None
    return row
