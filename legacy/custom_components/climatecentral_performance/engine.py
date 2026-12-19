"""Read-only performance estimates; no device commands or historical mutation."""
import math


def number(value):
    if isinstance(value, bool):
        return None
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError, OverflowError):
        return None


def bounded(value, low, high):
    v = number(value)
    return v if v is not None and low <= v <= high else None


def flow(value):
    return bounded(value, 1, 1500)


def pair_ready(values):
    return all(flow(values.get(f)) is not None for f in ('low', 'high'))


def moist_air(temp, rh, pressure=101325):
    """Humidity ratio kg/kg dry air, enthalpy kJ/kg dry air, dry-air density kg/m³.
    Buck saturation pressure (liquid water), sea-level pressure approximation.
    Restrict to liquid-water HVAC psychrometric range, including subzero air.
    """
    t, r = bounded(temp, -40, 60), bounded(rh, 0, 100)
    if t is None or r is None:
        return None
    p = 611.21 * math.exp((18.678-t/234.5)*t/(257.14+t)) if t >= 0 else 611.15 * math.exp((23.036-t/333.7)*t/(279.82+t))
    pv = p*r/100
    x = .621945*pv/(pressure-pv)
    return x, 1.006*t+x*(2501+1.86*t), (pressure-pv)/(287.055*(t+273.15))


def calculate(sample, config):
    """Current sample only. Signed net values, no interpolation or period claims."""
    mode, fan = sample.get('mode'), sample.get('fan')
    model = sample.get('model') if mode == 'heat' else 'measured_only' if mode == 'cool' else None
    heat_supply = config.get('heat_supply', {})
    cool_supply = config.get('cool_supply', {})
    heat_exhaust = config.get('heat_exhaust', {})
    cool_exhaust = config.get('cool_exhaust', {})
    supplied = {'low':250,'high':400} if model == 'assumed' else {'low':190,'high':300} if model == 'reference' else heat_supply if mode == 'heat' else cool_supply
    exhaust = heat_exhaust if mode == 'heat' else cool_exhaust
    calibrated = pair_ready(heat_supply) if mode == 'heat' else pair_ready(cool_supply)
    supply_ready = pair_ready(supplied) and model in ('assumed','reference','measured','measured_only','field_calibration_v1')
    ex_ready = pair_ready(exhaust)
    hose = config.get('hose')
    w = bounded(sample.get('watts'), 0, 10000)
    ti, to, room, outdoor = (bounded(sample.get(k), -40, 60) for k in ('inlet','outlet','room','outdoor'))
    threshold = bounded(config.get('cool_threshold' if mode == 'cool' else 'heat_threshold'), 100, 2000) or 300
    out = dict(ts=sample.get('ts'),mode=mode,fan=fan,model=model,watts=w,threshold=threshold,
               supply_m3h=flow(supplied.get(fan)) if supply_ready and mode in ('heat','cool') else None,
               exhaust_m3h=flow(exhaust.get(fan)) if ex_ready and mode in ('heat','cool') else None,
               calibration={k:pair_ready(v) for k,v in [('heat_supply',heat_supply),('heat_exhaust',heat_exhaust),('cool_supply',cool_supply),('cool_exhaust',cool_exhaust)]},
               measured=(model in ('measured','measured_only') and calibrated),hose=hose,
               inlet=ti,outlet=to,room=room,outdoor=outdoor,delta_c=None,compressor_est=None,
               gross_sensible_w=None,net_sensible_w=None,infiltration_sensible_w=None,
               gross_total_w=None,net_total_w=None,infiltration_total_w=None,latent_w=None,
               gross_sensible_ratio=None,net_sensible_ratio=None,gross_total_ratio=None,net_total_ratio=None,
               reason='not_applicable',net_reason='not_applicable',total_reason='not_applicable')
    if mode not in ('heat','cool','dry'):
        out['compressor_est'] = False if mode in ('off','fan_only') else None
        return out
    if sample.get('boot') or sample.get('fault') != 'off' or sample.get('source_fresh') is not True or w is None:
        out['reason']='invalid_sample'; return out
    # Boot/config flag applies to legacy heat model; missing warm flow must not block cooling.
    if mode=='heat' and sample.get('config_ready') is not True:
        out['reason']='awaiting_calibration' if not supply_ready else 'invalid_sample'; return out
    if sample.get('defrost') in ('suspected','defrost','defrosting') or sample.get('action') in ('defrost','defrosting'):
        out['reason']='defrost'; return out
    action=sample.get('action')
    out['compressor_est']=w>=threshold and action not in ('idle','off','fan','fan_only')
    if mode=='dry':
        out['reason']='dry_mode'; return out
    if not out['compressor_est'] or action in (('cooling','drying') if mode=='heat' else ('heating','drying')):
        out['reason']='inactive'; return out
    if not supply_ready or out['supply_m3h'] is None:
        out['reason']='awaiting_calibration'; return out
    if ti is None or to is None:
        out['reason']='missing_temperature'; return out
    delta=(to-ti) if mode=='heat' else (ti-to)
    out['delta_c']=delta
    if delta<=0:
        out['reason']='wrong_delta'; return out
    gross=.335*out['supply_m3h']*delta
    out.update(reason='ready',gross_sensible_w=gross,gross_sensible_ratio=gross/w)
    # Estimated incremental infiltration. Dual hose assumes balanced flow, not a measured result.
    loss=None
    if hose=='dual_hose':
        loss=0.0
    elif hose=='single_hose' and out['exhaust_m3h'] is not None and room is not None and outdoor is not None:
        loss=.335*out['exhaust_m3h']*((room-outdoor) if mode=='heat' else (outdoor-room))
    if loss is not None:
        out.update(net_reason='ready',infiltration_sensible_w=loss,net_sensible_w=gross-loss,net_sensible_ratio=(gross-loss)/w)
    else:
        out['net_reason']='missing_exhaust_or_temperature'
    if mode!='cool': return out
    rh=config.get('rh',{})
    i,o=moist_air(ti,rh.get('inlet')),moist_air(to,rh.get('outlet'))
    if i is None or o is None:
        out['total_reason']='missing_humidity'; return out
    # Flow measured at SUPPLY outlet, use outlet dry-air density for mass flow.
    mass=out['supply_m3h']*o[2]/3600
    total=mass*(i[1]-o[1])*1000
    if total<=0 or o[0]>i[0]+1e-7:
        out['total_reason']='inconsistent_humidity'; return out
    # Latent component uses the same mass flow and psychrometric sensible decomposition.
    sensible=mass*(1.006+1.86*i[0])*delta*1000
    out.update(total_reason='ready',gross_total_w=total,gross_total_ratio=total/w,latent_w=total-sensible)
    if hose=='dual_hose':
        total_loss=0.0
    elif hose=='single_hose' and out['exhaust_m3h'] is not None:
        r,a=moist_air(room,rh.get('room')),moist_air(outdoor,rh.get('outdoor'))
        # Exhaust density is not measured; approximate at room conditions. Signed load.
        total_loss=out['exhaust_m3h']*r[2]/3600*(a[1]-r[1])*1000 if r and a else None
    else: total_loss=None
    if total_loss is not None:
        out.update(infiltration_total_w=total_loss,net_total_w=total-total_loss,net_total_ratio=(total-total_loss)/w)
    return out
