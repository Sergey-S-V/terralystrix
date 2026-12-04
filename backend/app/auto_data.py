"""Project preparation and refresh, selected and paced by the application."""
import json,hashlib,math
from types import SimpleNamespace
from datetime import timedelta
from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,ConfigDict
from sqlalchemy import select,text
from shapely.geometry import shape,Point,box
from . import models as m
from .db import transaction
from .config import settings
from .automatic_sources import fresh

router=APIRouter(prefix='/api/automatic-data',tags=['Automatic data'])
ACTIVE=('queued','running','waiting_retry','waiting_browser','finalizing')

def city_scope(project):
    p=shape(project.territory_geojson).representative_point()
    if 'ростов' in project.city.casefold() and box(39.45,47.10,40,47.45).covers(p):return 'rostov'
    if 'моск' in project.city.casefold() and box(37.2,55.5,37.9,56).covers(p):return 'moskovsky'
    return None

def population_choice(manifests,territory,point=None):
    """Newest valid epoch first; require whole scope where possible."""
    candidates=[];anchor=Point(*point) if point else territory.representative_point()
    for row in manifests:
        try:
            cover=shape(row['coverage']);year=row['year']
            if type(year)!=int or year>m.now().year or row.get('units') not in ('people_per_cell','people_per_km2') or not cover.is_valid or not cover.covers(anchor):continue
            fraction=cover.intersection(territory).area/max(territory.area,1e-15)
            candidates.append((not cover.covers(territory),-year,-fraction,str(row['id']),row))
        except (KeyError,ValueError,TypeError):continue
    return sorted(candidates,key=lambda r:r[:4])[0][-1] if candidates else None

class PrepareIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    project_id:str
    candidate_id:str|None=None

def request(project_id,candidate_id=None):
    from .preparation import ensure
    return ensure(project_id,candidate_id)

def _legacy_request(project_id,candidate_id=None):
    from .jobs import enqueue
    with transaction() as session:
        session.execute(text('SELECT pg_advisory_xact_lock(hashtext(:key))'),{'key':'auto-data:'+project_id})
        project=session.get(m.Project,project_id)
        if not project or project.archived:raise HTTPException(404,'Рабочая зона не найдена')
        from .project_cache import reuse,research_cache
        reuse(session,project);research_cache(session,project)
        activation=session.get(m.AppSetting,'auto-data:'+project_id)
        if not activation:
            activation=m.AppSetting(key='auto-data:'+project_id,value={'enabled':True})
            session.add(activation)
        c=None
        if candidate_id:
            c=session.get(m.Candidate,candidate_id)
            if not c or c.project_id!=project_id or (c.properties or {}).get('deleted_at'):raise HTTPException(404,'Локация не найдена')
            activation.value={**activation.value,'candidate_id':candidate_id}
        elif activation.value.get('candidate_id'):
            c=session.get(m.Candidate,activation.value['candidate_id'])
            if c and c.project_id==project_id and not (c.properties or {}).get('deleted_at'):candidate_id=c.id
            else:c=None;activation.value={**activation.value,'candidate_id':None}
        recent=session.scalar(select(m.JobRun).where(m.JobRun.project_id==project_id,m.JobRun.kind=='auto_data').order_by(m.JobRun.created_at.desc()).limit(1))
        if recent and recent.state in ACTIVE:return {'id':recent.id,'state':recent.state,'reused':True}
        from .automatic_retry import reusable,needs_retry
        candidate_revision=c.revision if c else None
        if recent and recent.config.get('growth_inputs_version')==9 and reusable(recent,project.revision,candidate_id,candidate_revision,m.now()):return {'id':recent.id,'state':recent.state,'reused':True}
        retrying=bool(recent and needs_retry(recent))
        streak=min(4,int(recent.config.get('automatic_retry_streak',0))+1) if retrying else 0
        predecessor=recent.id if recent else 'first'
        config={'project_id':project.id,'candidate_id':candidate_id,'candidate_revision':candidate_revision,'automatic_retry_streak':streak,'project_revision':project.revision,'territory':project.territory_geojson,'analysis_crs':project.analysis_crs,'request_key':f'auto-data:{project.id}:{project.revision}:{candidate_id or "area"}:{candidate_revision}:{predecessor}:{int(m.now().timestamp()//1800)}'}
    config['growth_inputs_version']=9
    job=enqueue('auto_data',config,project_id)
    return {'id':job.id,'state':job.state,'reused':False}

@router.post('/prepare',status_code=202)
def prepare(values:PrepareIn):return request(values.project_id,values.candidate_id)

@router.get('/status')
def status(project_id:str,candidate_id:str|None=None):
    from .population import datasets
    with transaction() as session:
        p=session.get(m.Project,project_id)
        if not p:raise HTTPException(404,'Проект не найден')
        c=session.get(m.Candidate,candidate_id) if candidate_id else None
        if candidate_id and (not c or c.project_id!=p.id):raise HTTPException(404,'Локация не найдена')
        job=session.scalar(select(m.JobRun).where(m.JobRun.project_id==project_id,m.JobRun.kind=='auto_data').order_by(m.JobRun.created_at.desc()).limit(1))
        rejected={v['id'] for v in ((job.result.get('layers',{}).get('population',{}).get('checks',[])) if job else []) if v.get('status')=='rejected'}
        manifests=[v for v in datasets() if v['id'] not in rejected];territory=shape(p.territory_geojson);selected=population_choice(manifests,territory,(c.lon,c.lat) if c else None)
        # The worker records the provider that actually passed checksum and
        # coverage validation. Prefer that durable result when a later catalogue
        # scan is temporarily incomplete or sees a stale cached index.
        recorded=((job.result or {}).get('layers',{}).get('population',{}) if job else {})
        recorded_id=recorded.get('dataset_id')
        if selected is None and recorded_id:
            recorded_manifest=next((v for v in manifests if v.get('id')==recorded_id),None)
            if recorded_manifest:
                try:
                    from .population import load_dataset
                    load_dataset(recorded_id)
                    if shape(recorded_manifest['coverage']).intersects(territory):selected=recorded_manifest
                except Exception: selected=None
        from .automatic_retry import retry_interval
        interval=retry_interval(job) if job else timedelta(minutes=30)
        next_check=(job.updated_at or job.created_at)+interval if job and job.state not in ACTIVE else None
        if job and job.config.get('preparation_version'):
            retries=[r['retry_at'] for r in job.result.get('layers',{}).values() if r.get('retry_at')]
            return {'project_id':p.id,'automatic':True,'refresh_check_minutes':1,'minimum_retry_hours':None,'next_check_at':min(retries) if retries else None,'population':selected,
                    'independent_layers':True,'job':{'id':job.id,'state':job.state,'progress':job.progress,'result':job.result,'error':job.last_error},'property_scope_supported':city_scope(p) is not None}
        return {'project_id':p.id,'automatic':True,'refresh_check_minutes':5,'minimum_retry_hours':interval.total_seconds()/3600,'next_check_at':next_check.isoformat() if next_check else None,'population':selected,'job':{'id':job.id,'state':job.state,'progress':job.progress,'result':job.result,'error':job.last_error} if job else None,'property_scope_supported':city_scope(p) is not None}

def record(job_id,layer,result,progress):
    with transaction() as session:
        job=session.get(m.JobRun,job_id)
        if job.cancel_requested:job.state='cancelled';return False
        job.result={**job.result,'layers':{**job.result.get('layers',{}),layer:result},'stage':layer};job.progress=progress;job.updated_at=m.now()
        return True

def construction(project):
    from .automatic_sources import overpass
    from .research_routes import save
    territory=shape(project.territory_geojson)
    from .geoanalysis import projected
    if projected(territory,project.analysis_crs).area>100_000_000:raise ValueError('Автоматический HTTP вырез строительства ограничен 100 км²')
    w,s,e,n=territory.bounds
    body,meta=overpass(f'[out:json][timeout:25];(nwr[building=construction]({s},{w},{n},{e});nwr[construction]({s},{w},{n},{e}););out center tags;')
    rows=[]
    for item in json.loads(body)['elements'][:10000]:
        tags=item.get('tags',{});p=item.get('center',item)
        if tags.get('highway') or tags.get('railway') or 'lon' not in p or 'lat' not in p:continue
        lon,lat=p['lon'],p['lat']
        if not math.isfinite(lon) or not math.isfinite(lat) or not territory.covers(Point(lon,lat)):continue
        identity=str(item['type'])+'/'+str(item['id']);flats=str(tags.get('building:flats',''))
        residential=tags.get('construction') in ('apartments','residential') or tags.get('building:use')=='residential' or flats.isdigit() and int(flats)>0
        rows.append({'key':'osm:'+identity,'name':tags.get('name') or 'Строительство OSM '+identity,'address':', '.join(str(tags[k]) for k in ('addr:street','addr:housenumber') if tags.get(k)) or None,'lon':lon,'lat':lat,'status':'osm_construction_observed','is_residential':bool(residential),'planned_flats':int(flats) if flats.isdigit() and 0<int(flats)<100000 else None,'commissioning_date':tags.get('construction:completion_date') or tags.get('opening_date'),'source':'OpenStreetMap construction tags','source_url':'https://www.openstreetmap.org/'+identity,'observed_at':meta['observed_at'],'data_epoch':meta['data_epoch'],'coordinate_source':'osm node' if item['type']=='node' else 'geometry center'})
    save(project.id,'construction',rows,'OpenStreetMap construction tags',meta['url'])
    raw=settings.data_dir/'raw'/('auto-construction-'+hashlib.sha256(body).hexdigest()+'.json');raw.write_bytes(body)
    return {'status':'available' if rows else 'empty_observed','records':len(rows),'manifest':meta,'note':'Картографические отметки; официальный ввод и заселение не подтверждены'}

def check_context(project,slug):
    from .statistics_refresh import refresh
    from .research_routes import prepared_context as discover_context
    regions={c.get('region') for c in discover_context(project.id) if c.get('kind')=='demography'}
    # Empty storage after a reset must not disable automatic statistics discovery.
    if slug in ('rostov','moskovsky'):regions.add({'rostov':'Rostov','moskovsky':'Moscow'}[slug])
    refreshes=[refresh(region) for region in sorted(regions) if region]
    from .economic_statistics import refresh as refresh_economics
    refreshes.extend({**refresh_economics(region),'kind':'wages_and_expenditure'} for region in sorted(regions) if region)
    from .household_statistics import refresh as refresh_households
    refreshes.extend({**refresh_households(region),'kind':'household_census'} for region in sorted(regions) if region)
    from .research_routes import prepared_context
    from .adapters import fetch
    from urllib.parse import urlparse
    contexts=prepared_context(project.id);attempts=[]
    # Aggregate values retain their statistical period, even after successful re-download.
    urls={str(r.get('source_url')) for v in contexts if v.get('kind')=='demography' for r in v.get('rows',[]) if r.get('source_url')}
    urls.update(v['source_url'] for v in contexts if v.get('kind')=='demography' and v.get('source_url'))
    home={'rostov':'https://61.rosstat.gov.ru/','moskovsky':'https://77.rosstat.gov.ru/'}
    if slug in home:urls.add(home[slug])
    for url in sorted(urls)[:3]:
        host=urlparse(url).hostname
        if host not in ('61.rosstat.gov.ru','77.rosstat.gov.ru','rosstat.gov.ru','www.rosstat.gov.ru'):continue
        try:
            body,meta=fetch(url,{host},max_bytes=8*1024*1024,max_seconds=12)
            path=settings.data_dir/'raw'/('auto-statistics-'+meta['checksum']+'.input');path.write_bytes(body)
            attempts.append({'url':url,'status':'reachable','checked_at':meta['observed_at'],'data_period_changed':False})
        except Exception as error:attempts.append({'url':url,'status':'unavailable','reason':str(error)[:250]})
    return {'status':'historical_aggregate' if contexts else 'unavailable','automatic_table_refresh':refreshes,'attempts':attempts,'periods':sorted({str(r['period']) for v in contexts if v.get('kind')=='demography' for r in v.get('rows',[]) if r.get('period')}),'note':'Доходы и агрегаты домохозяйств извлекаются автоматически при подтверждённых территории, единицах и периоде. Квартал, полугодие, год и дата переписи сохраняются раздельно. Региональные значения не считаются измерениями рабочей зоны.'}

def run(job_id):
    from .report_preparation import child as execute_child
    def child(parent,kind,config):
        try:return execute_child(parent,kind,config)
        except Exception as error:return {'state':'failed','error':{'message':str(error)[:250]}}
    from .research_routes import latest,current_gtfs
    from .population import datasets,load_dataset
    with transaction() as session:
        parent=session.get(m.JobRun,job_id);p=session.get(m.Project,parent.project_id);c=session.get(m.Candidate,parent.config.get('candidate_id')) if parent.config.get('candidate_id') else None
        if p.revision!=parent.config['project_revision']:raise ValueError('Рабочая зона изменена; будет подготовлена её новая версия')
        active=session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.project_id==p.id,m.DatasetVersion.source_id=='osm',m.DatasetVersion.active.is_(True))).all()
    slug=city_scope(p);territory=shape(p.territory_geojson)
    if not record(job_id,'catalogue',{'status':'checking'},5):return
    usable=[d for d in active if fresh(d.manifest,7) and fresh(d.manifest,2,epoch=True) and d.manifest.get('project_revision')==p.revision and d.manifest.get('adapter_version')=='osm/2-categories1']
    result={'status':'fresh_cached','dataset_ids':[d.id for d in usable]} if usable else child(parent,'collect',{'source':'osm','mode':'live','categories':[],'territory':p.territory_geojson,'project_revision':p.revision,'analysis_crs':p.analysis_crs,'budget':{'max_requests':3,'max_bytes':16*1024*1024,'max_seconds':100,'max_records':10000,'pause_seconds':1}})
    if not record(job_id,'catalogue',result,20):return
    with transaction() as session:
        network=session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.project_id==p.id,m.DatasetVersion.source_id=='vkusvill',m.DatasetVersion.active.is_(True))).all()
    network_usable=[d for d in network if fresh(d.manifest,7) and d.manifest.get('project_revision')==p.revision]
    network_result={'status':'fresh_cached','dataset_ids':[d.id for d in network_usable]} if network_usable else child(parent,'collect',{'source':'vkusvill','mode':'live','categories':[],'territory':p.territory_geojson,'project_revision':p.revision,'analysis_crs':p.analysis_crs,'budget':{'max_requests':3,'max_bytes':16*1024*1024,'max_seconds':45,'max_records':10000,'pause_seconds':1}})
    if not record(job_id,'network_catalogue',network_result,22):return
    catalogue_attempts=[]
    for source in ('alltheplaces','overture'):
        with transaction() as session:
            existing=session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.project_id==p.id,m.DatasetVersion.source_id==source,m.DatasetVersion.active.is_(True))).all()
        usable=[d for d in existing if fresh(d.manifest,7) and d.manifest.get('project_revision')==p.revision and d.manifest.get('adapter_version')==source+'/auto-2']
        alternative={'status':'fresh_cached','dataset_ids':[d.id for d in usable]} if usable else child(parent,'collect',{'source':source,'mode':'live','categories':[],'territory':p.territory_geojson,'project_revision':p.revision,'analysis_crs':p.analysis_crs,'budget':{'max_requests':100,'max_bytes':50_000_000,'max_seconds':90,'max_records':10000,'pause_seconds':.3}})
        catalogue_attempts.append({'source':source,**alternative})
        if not record(job_id,'alternative_catalogues',{'status':'checked','attempts':catalogue_attempts},24):return
    # Always check alternatives, not only the source that happened to answer first.
    from .property_jobs import candidate_sources,needs_collection,batch_budget
    offers=[]
    if slug:
        for source in candidate_sources(slug):
            path=settings.data_dir/'prepared'/'offers'/f'{slug}-{source}-offers.json'
            try:feed=json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
            except (ValueError,OSError):feed={}
            if not needs_collection(feed):offers.append({'source':source,'status':'fresh_cached','offers':len(feed['offers'])});continue
            offers.append({'source':source,**child(parent,'property_collect',{'city':slug,'source':source,'max_cards':500,'refresh_addresses':not (settings.data_dir/'prepared'/f'{slug}-addresses.json').is_file(),'budget':batch_budget(source)})})
            if not record(job_id,'properties',{'attempts':offers},40):return
    if not record(job_id,'properties',{'status':'checked' if slug else 'unsupported_scope','attempts':offers},45):return
    selected=None;checks=[]
    remaining=datasets()
    while remaining:
        selected=population_choice(remaining,territory,(c.lon,c.lat) if c else None)
        if selected is None:break
        try:load_dataset(selected['id']);checks.append({'id':selected['id'],'status':'selected'});break
        except Exception as error:
            checks.append({'id':selected['id'],'status':'rejected','reason':str(error)[:250]});remaining=[v for v in remaining if v['id']!=selected['id']];selected=None
    try:
        if selected is None:
            from .report_population import prepare
            anchor=territory.representative_point();point=c or SimpleNamespace(lon=anchor.x,lat=anchor.y,id=p.id)
            selected=prepare(point,p.analysis_crs)
        population={'status':'historical_model','dataset_id':selected['id'],'year':selected['year'],'coverage_complete':shape(selected['coverage']).covers(territory),'checks':checks,'note':'Год модели сохраняется. Это не текущая перепись и не измеренный поток.'}
    except Exception as error:population={'status':'unavailable','checks':checks,'reason':str(error)[:250]}
    if not record(job_id,'population',population,60):return
    previous=latest(p.id,'construction')
    try:
        result={'status':'fresh_cached','dataset_id':previous['id']} if previous and fresh({'observed_at':max((r.get('observed_at','') for r in previous.get('data',[])),default=None)},7) else construction(p)
    except Exception as error:result={'status':'unavailable','reason':str(error)[:250],'previous_version_preserved':True}
    from .construction_sources import refresh as refresh_construction_sources
    try:
        public=refresh_construction_sources(p,slug)
        result={**result,'public_sources':public}
        if public.get('records') and result.get('status')=='unavailable':result['status']='partial'
    except Exception as error:result={**result,'public_sources':{'status':'unavailable','reason':str(error)[:250]}}
    if not record(job_id,'construction',result,70):return
    if not record(job_id,'demography',check_context(p,slug),80):return
    from .labour_market import refresh as refresh_labour
    from .local_environment import refresh as refresh_environment
    from .business_reference_sources import refresh as refresh_network_conditions
    for layer,collector in (('labour',lambda:refresh_labour(p,slug)),('local_environment',lambda:refresh_environment(p)),('network_conditions',lambda:refresh_network_conditions(p))):
        try:result=collector()
        except Exception as error:result={'status':'unavailable','reason':str(error)[:250],'previous_version_preserved':True}
        if not record(job_id,layer,result,82):return
    from .automatic_routing import refresh as refresh_routing
    if not record(job_id,'routing',refresh_routing(p),84):return
    from .auto_transit import refresh as refresh_transit
    if not record(job_id,'transit',refresh_transit(p,slug),85):return
    try:
        from .browser_sweeps import status as sweep_status,start,SweepInput
        existing=sweep_status(p.id)['sweep']
        if existing and existing['state'] in ('running','waiting_browser','waiting_user'):browser={'status':'plan_preserved','sweep':existing}
        else:
            cell=max(1500,int(math.ceil(math.sqrt(territory.area)*111000/15/500)*500))
            browser={'status':'queued','sweep':start(SweepInput(project_id=p.id,candidate_id=c.id if c else None,cell_m=min(5000,cell),request_key='automatic-browser:'+job_id))}
    except Exception as error:browser={'status':'unavailable','reason':str(error)[:250]}
    if not record(job_id,'browser',browser,95):return
    if not record(job_id,'measured_footfall',{'status':'unavailable','reason':'В реестре нет проверенного публичного источника локальных измерений. Потенциал рассчитывается отдельно.'},98):return
    with transaction() as session:
        job=session.get(m.JobRun,job_id);layers=job.result.get('layers',{})
        job.state='partial' if any(v.get('status') in ('unavailable','unsupported_scope') or v.get('state') in ('failed','waiting_retry') for v in layers.values()) else 'completed';job.progress=100;job.updated_at=m.now()
        job.result={**job.result,'stage':'Проверка завершена','manual_input_required':False}
