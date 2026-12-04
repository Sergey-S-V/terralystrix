"""Refresh a registered public timetable, fall back to validated earlier versions."""
import tempfile
from pathlib import Path
from datetime import date
from .adapters import fetch
from .automatic_sources import fresh
from .research import parse_gtfs_zip
from .research_routes import current_gtfs,save
from .models import now
from .config import settings
from .gtfs_trim import trim

PROVIDERS=(('community-producer','https://greens3.transitpdf.com/files/sourcedata/moscow-official.zip',None),('community-archive','https://files.mobilitydatabase.org/mdb-3226/mdb-3226-202606301640/mdb-3226-202606301640.zip','2026-06-30'))

def refresh(project,slug):
    old=current_gtfs(project.id);attempts=[]
    if old and fresh({'observed_at':old.get('data',{}).get('source_checked_at')},1):return {'status':'cached','dataset_id':old['id'],'checked_at':old['data']['source_checked_at'],'attempts':old['data'].get('provider_attempts',[])}
    if slug!='moskovsky':return {'status':'unavailable','attempts':[],'note':'В реестре нет проверенного публичного GTFS этой территории. Остановки OSM не подставляются вместо расписания.'}
    from urllib.parse import urlparse
    from shapely.geometry import shape
    for name,url,epoch in PROVIDERS:
        try:
            body,meta=fetch(url,{urlparse(url).hostname,'greens3.transitpdf.com','files.mobilitydatabase.org'},max_bytes=75*1024*1024,max_seconds=90)
            with tempfile.TemporaryDirectory(prefix='bestplaces-gtfs-') as root:
                source=Path(root)/'source.zip';source.write_bytes(body);target=Path(root)/'regional.zip'
                counts=trim(source,target,shape(project.territory_geojson).bounds)
                feed=parse_gtfs_zip(target.read_bytes())
            today=date.today().isoformat()
            if not feed.get('feed_start') or not feed.get('feed_end') or not feed['feed_start']<=today<=feed['feed_end']:raise ValueError('Календарь не покрывает текущую дату')
            attempts.append({'source':name,'url':url,'status':'selected','data_epoch':epoch})
            feed.update(source_checked_at=meta['observed_at'],source_archive_date=epoch,provider_attempts=attempts,source_checksum=meta['checksum'])
            raw=settings.data_dir/'raw'/('automatic-gtfs-'+meta['checksum']+'.zip');raw.write_bytes(body)
            version=save(project.id,'gtfs',feed,'Moscow Community GTFS',meta['url'])
            return {'status':'historical_schedule' if epoch else 'calendar_valid','dataset_id':version['id'],'counts':counts,'attempts':attempts,'checked_at':meta['observed_at'],'note':'Сторонний GTFS, без realtime; дата архива сохранена отдельно от даты проверки.'}
        except Exception as error:attempts.append({'source':name,'url':url,'status':'rejected','reason':str(error)[:250]})
    return {'status':'historical_schedule' if old else 'unavailable','dataset_id':old['id'] if old else None,'attempts':attempts,'checked_at':now().isoformat(),'note':'Новые поставщики не дали пригодный ответ. Сохранённое расписание с действующим календарём оставлено; актуальность рейсов не подтверждена.'}
