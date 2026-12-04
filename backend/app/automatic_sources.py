"""Fixed public providers; bounded failover without user URLs or credentials."""
import json,time
from datetime import datetime,timezone
from urllib.parse import urlparse
from .adapters import AdapterError,fetch

OVERPASS=('https://overpass-api.de/api/interpreter','https://overpass.private.coffee/api/interpreter')

def observation_age(value,at=None):
    try:
        dt=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if dt.tzinfo is None:dt=dt.replace(tzinfo=timezone.utc)
        seconds=((at or datetime.now(timezone.utc))-dt).total_seconds()
        return seconds/86400 if seconds>=-300 else None
    except (TypeError,ValueError):return None

def fresh(manifest,days,*,epoch=False):
    age=observation_age(manifest.get('data_epoch') if epoch else manifest.get('observed_at') or manifest.get('retrieved_at'))
    return age is not None and 0<=age<=days and manifest.get('status') not in ('failed','empty','unavailable')

def overpass(query,*,max_bytes=8*1024*1024,max_seconds=90,on_request=None,pause_seconds=1):
    started=time.monotonic();attempts=[]
    for url in OVERPASS:
        remaining=max_seconds-(time.monotonic()-started)
        if remaining<=1:break
        try:
            body,meta=fetch(url,{urlparse(url).hostname},max_bytes,{'data':query},max_seconds=min(45,remaining),on_request=on_request,pause_seconds=pause_seconds)
            payload=json.loads(body)
            if not isinstance(payload.get('elements'),list) or payload.get('remark'):raise AdapterError('schema_changed','Неполный ответ Overpass')
            epoch=(payload.get('osm3s') or {}).get('timestamp_osm_base')
            if not fresh({'data_epoch':epoch},2,epoch=True):raise AdapterError('stale_source','Дата базы OSM неизвестна или старше двух дней')
            attempts.append({'url':url,'status':'selected','data_epoch':epoch})
            return body,{**meta,'data_epoch':epoch,'provider_attempts':attempts}
        except (AdapterError,ValueError) as error:
            attempts.append({'url':url,'status':'rejected','kind':getattr(error,'kind','invalid_response'),'reason':str(error)[:250],'retry_after':getattr(error,'retry_after',None)})
    error=AdapterError('providers_unavailable','Все публичные каналы OSM недоступны или устарели; сохранённые данные оставлены')
    error.attempts=attempts
    raise error
