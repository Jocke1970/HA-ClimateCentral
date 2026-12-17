"""Read-only scheduler handover preflight. Never arm a timer or call a service."""
from .schedule_engine import next_rule

def preflight(snapshot, staged, legacy_domains, now, zone):
    data=snapshot.get("scheduler")
    result={"control_enabled":False,"activation_supported":False,
            "legacy_scheduler_active":"climatecentral_scheduler" in legacy_domains,
            "staged_generation":(staged or {}).get("generation"),"timer":None,
            "next_future_rule":None,"rules":0,"consumed_markers":0,"blockers":["activation_not_implemented"]}
    if result["legacy_scheduler_active"]:
        result["blockers"].append("legacy_scheduler_active")
    if not result["staged_generation"]:
        result["blockers"].append("no_verified_generation")
    else:
        result["blockers"].append("final_quiescent_verification_required")
    if snapshot.get("scheduler_status")!="valid" or not data:
        result["blockers"].append("scheduler_source_not_valid")
        return result
    timer=data.get("timer")
    if timer:
        result["timer"]={"id":timer["id"],"at":timer["at"],"status":"future_requires_explicit_activation" if timer["at"]>now else "expired_do_not_replay"}
    result["rules"]=len(data["rules"])
    result["consumed_markers"]=sum(bool(r.get("last_day")) for r in data["rules"])
    if data["schedule_enabled"]:
        result["next_future_rule"]=next_rule(data["rules"],now,zone)
    return result
