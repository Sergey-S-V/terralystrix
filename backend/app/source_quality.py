"""Deterministic source health and fallback helpers.

The UI may display source choices, but selection is made by these rules so a
missing or stale feed never silently becomes zero data.
"""
from datetime import datetime,timezone
from typing import Any

def age_days(value:Any)->int|None:
    if not value:return None
    try:
        dt=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if dt.tzinfo is None:dt=dt.replace(tzinfo=timezone.utc)
        return max(0,(datetime.now(timezone.utc)-dt).days)
    except (TypeError,ValueError):return None

def assess(manifest:dict|None,*,max_age_days:int|None=None,required_fields:tuple[str,...]=())->dict:
    m=manifest or {};age=age_days(m.get('observed_at') or m.get('retrieved_at'))
    missing=[key for key in required_fields if m.get(key) in (None,'',[],{})]
    reasons=[]
    if m.get('status') in ('failed','unavailable','empty'):reasons.append('source_status:'+str(m.get('status')))
    if m.get('coverage') in (None,{},[]):reasons.append('coverage_missing')
    if missing:reasons.append('required_missing:'+','.join(missing))
    if max_age_days is not None:
        from .automatic_sources import observation_age
        exact_age=observation_age(m.get('observed_at') or m.get('retrieved_at'))
        if exact_age is None:reasons.append('observation_date_unknown')
        elif exact_age>max_age_days:reasons.append('stale')
        if m.get('data_epoch'):
            epoch_age=observation_age(m['data_epoch'])
            if epoch_age is None:reasons.append('data_epoch_invalid')
            elif epoch_age>max_age_days:reasons.append('data_epoch_stale')
    return {'quality_status':'available' if not reasons else 'rejected','freshness_days':age,'reasons':reasons,'coverage_present':bool(m.get('coverage')),'required_missing':missing}

def choose(candidates:list[dict],*,max_age_days:int|None=None,required_fields:tuple[str,...]=())->tuple[dict|None,list[dict]]:
    checked=[]
    for item in candidates:
        result=assess(item.get('manifest',item),max_age_days=max_age_days,required_fields=required_fields)
        checked.append({**item,'quality':result})
    usable=[item for item in checked if item['quality']['quality_status']=='available']
    usable.sort(key=lambda item:(item['quality']['freshness_days'] is None,item['quality']['freshness_days'] or 0))
    return (usable[0] if usable else None),checked
