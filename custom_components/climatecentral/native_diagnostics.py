"""Pure, conservative diagnostics for native minute samples. No appliance control."""
from .performance_engine import bounded, number


def contiguous(a, b):
    return (a is not None and a["session"] == b["session"] and a["seq"]+1 == b["seq"]
            and 0 < b["sample"]["ts"]-a["sample"]["ts"] <= 90)


def known_pair(a, b):
    if not contiguous(a,b):
        return False
    sa,sb=a["sample"],b["sample"]
    return (sa.get("source_fresh") is True and sb.get("source_fresh") is True
            and sa.get("connection_epoch") is not None
            and sa["connection_epoch"]==sb.get("connection_epoch")
            and sa.get("fault")==sb.get("fault")=="off")


def compressor(record):
    s=record["sample"]
    w=bounded(s.get("watts"),0,100000)
    if w is None or s.get("source_fresh") is not True or s.get("fault")!="off":
        return None
    if s.get("mode") in ("off","fan_only"):
        return False
    if s.get("mode") not in ("heat","cool","dry"):
        return None
    key="cool_threshold" if s["mode"]=="cool" else "heat_threshold"
    threshold=bounded(record["config"].get(key),100,2000)
    return w>=threshold if threshold is not None else None


def fan_running(record):
    s=record["sample"]
    w=bounded(s.get("watts"),0,100000)
    if w is None or s.get("source_fresh") is not True:
        return None
    if s.get("mode")=="off":
        return False
    return w>=25 if s.get("mode") in ("heat","cool","dry","fan_only") else None


class Diagnostics:
    def __init__(self):
        self.prev=None
        self.base=None
        self.defrost=None
        self.cycle=None

    def observe(self, record):
        """Returns exclusion flag, observed transitions and a completed event, if any."""
        s=record["sample"]; p=self.prev; self.prev=record
        now=s["ts"]
        prior=p["sample"] if p else {}
        good=known_pair(p,record)
        mode=s.get("mode")
        same_mode=good and mode==prior.get("mode")
        # No cycle inferred across mode, connection, restart or missing-meter boundaries.
        active, prev=compressor(record), compressor(p) if p else None
        start=False; completed=None
        if not same_mode or active is None or prev is None:
            self.cycle=None
        elif prev is False and active is True:
            self.cycle=now; start=True
        elif prev is True and active is False:
            if self.cycle is not None:
                completed={"start":self.cycle,"end":now,"seconds":now-self.cycle}
            self.cycle=None

        explicit=good and mode=="heat" and s.get("action") in ("defrost","defrosting")
        ti,to,internal,w=(number(s.get(k)) for k in ("inlet","outlet","internal","watts"))
        delta=to-ti if ti is not None and to is not None else None
        valid=(same_mode and mode=="heat" and s.get("fan")==prior.get("fan") and s.get("fan") in ("low","high")
               and None not in (delta,internal,w) and bounded(prior.get("watts"),0,100000) is not None)
        threshold=bounded(record["config"].get("heat_threshold"),100,2000) or 300
        event=None
        exclude=bool(mode=="heat" and s.get("action") in ("defrost","defrosting"))
        # Explicit reported action is separate from the inferred legacy heuristic.
        if not good or not same_mode or mode!="heat":
            self.base=self.defrost=None
        elif self.defrost and self.defrost["kind"]=="reported":
            d=self.defrost
            if now-d["start"]>900:
                self.defrost=None
            elif not explicit and s.get("action") in ("heating","idle","off"):
                if None not in (d["energy"],w,number(prior.get("watts"))):
                    d["energy"]+=(w+number(prior["watts"]))*(now-prior["ts"])/7200000
                else:
                    d["energy"]=None
                event={"kind":"reported","start":d["start"],"end":now,"seconds":now-d["start"],"electricity_kwh":d["energy"]}
                exclude=True
                self.defrost=None
            elif explicit:
                if None not in (d["energy"],w,number(prior.get("watts"))):
                    d["energy"]+=(w+number(prior["watts"]))*(now-prior["ts"])/7200000
                else:
                    d["energy"]=None
                exclude=True
            else:
                self.defrost=None
        elif explicit:
            self.base=None
            # A restored or already-reported action is not a newly observed start.
            if prior.get("action") in ("heating","idle","off"):
                self.defrost={"kind":"reported","start":now,"energy":0.0}
            else:
                self.defrost=None
            exclude=True
        elif not valid:
            self.base=self.defrost=None
        elif self.defrost:
            d=self.defrost
            exclude=True
            age=now-d["start"]
            d["energy"]+=(w+number(prior["watts"]))*(now-prior["ts"])/7200000
            d["powered"]=d["powered"] or (w>=threshold and delta<12)
            recovered=w>=threshold and delta>=12 and to>=d["outlet"]-4 and internal>=d["internal"]-3
            d["recovery"]=d["recovery"]+1 if recovered else 0
            if age>900:
                self.defrost=self.base=None
            elif d["recovery"]>=2:
                if d["powered"] and age>=120:
                    event={"kind":"suspected","start":d["start"],"end":now,"seconds":age,"electricity_kwh":d["energy"]}
                self.defrost=None
                self.base={"ts":now,"outlet":to,"internal":internal,"delta":delta}
        elif self.base and now-self.base["ts"]<=600 and self.base["outlet"]-to>=5 and self.base["internal"]-internal>=2 and self.base["delta"]-delta>=5:
            self.defrost={"kind":"suspected","start":prior["ts"],"outlet":self.base["outlet"],"internal":self.base["internal"],
                          "energy":(w+number(prior["watts"]))*(now-prior["ts"])/7200000,"powered":w>=threshold,"recovery":0}
            self.base=None
            exclude=True
        elif w>=threshold and delta>=12 and (not self.base or now-self.base["ts"]>600 or (to>=self.base["outlet"]-1 and internal>=self.base["internal"]-1)):
            self.base={"ts":now,"outlet":to,"internal":internal,"delta":delta}
        elif self.base and now-self.base["ts"]>600:
            self.base=None
        return {"compressor_est":active,"cycle_started":start,"cycle_completed":completed,
                "defrost_status":self.defrost["kind"] if self.defrost else "normal" if valid else "unknown",
                "defrost_event":event,"exclude_thermal":exclude}
