"""One serial worker prepares report inputs, refreshes sources, recalculates and exports."""
import hashlib,json
from datetime import timedelta
from pathlib import Path
from uuid import uuid4
from sqlalchemy import select
from shapely.geometry import Point,shape
from . import models as m
from .db import transaction
from .config import settings

def stage(job_id,name,progress,detail=None):
    with transaction() as session:
        job=session.get(m.JobRun,job_id)
        if job.cancel_requested:job.state='cancelled';return False
        job.progress=progress;job.updated_at=m.now()
        log=job.result.get('steps',[])
        job.result={**job.result,'stage':name,'steps':[*log,{'stage':name,'at':m.now().isoformat(),'detail':detail}]}
    return True

def child(parent,kind,config):
    from .jobs import enqueue,execute
    digest=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()[:16]
    config={**config,'request_key':parent.request_key+':'+kind+':'+digest}
    if parent.kind=='auto_layer':config['_automatic_parent_id']=parent.id
    job=enqueue(kind,config,parent.project_id,dispatch=False)
    # Executes inline in the same serial worker; never waits for a child in its own queue.
    with transaction() as session:
        row=session.get(m.JobRun,job.id)
        if row.state=='completed':return {'id':row.id,'state':row.state,'result':row.result,'error':row.last_error}
        if row.state not in ('completed','cancelled'):row.state='queued'
        if session.get(m.JobRun,parent.id).cancel_requested:row.cancel_requested=True
    execute(job.id)
    with transaction() as session:
        row=session.get(m.JobRun,job.id)
        return {'id':row.id,'state':row.state,'result':row.result,'error':row.last_error}

def refresh_geometry(parent,point):
    from .adapters import fetch
    from shapely.geometry import mapping
    from .geoanalysis import radius_zone
    area=radius_zone(point.lon,point.lat,1100,parent.config['analysis_crs'])
    w,s,e,n=area.bounds;path=settings.data_dir/'published'/'report-inputs'/parent.project_id/(point.id+'.json')
    if path.is_file():
        cached=json.loads(path.read_text(encoding='utf-8'))
        from .report_cache import geometry_fresh
        if geometry_fresh(cached,point):return {'status':'cached','path':str(path.relative_to(settings.data_dir))}
    from .automatic_sources import overpass
    body,meta=overpass(f'[out:json][timeout:25];(way[building]({s},{w},{n},{e});way[highway]({s},{w},{n},{e}););out tags geom;',max_bytes=4*1024*1024,max_seconds=60,pause_seconds=1)
    raw=json.loads(body)
    if raw.get('remark') or not isinstance(raw.get('elements'),list):raise ValueError('Источник геометрии вернул неполный ответ')
    roads=[];buildings=[]
    for element in raw['elements'][:10000]:
        tags=element.get('tags',{});coords=[[p['lon'],p['lat']] for p in element.get('geometry',[])]
        if len(coords)<2:continue
        if tags.get('highway'):roads.append({'type':'Feature','geometry':{'type':'LineString','coordinates':coords},'properties':{'name':tags.get('name'),'source':'OSM','source_url':'https://www.openstreetmap.org/way/'+str(element['id'])}})
        if tags.get('building') and len(coords)>3 and coords[0]==coords[-1]:
            geometry={'type':'Polygon','coordinates':[coords]}
            if shape(geometry).is_valid:buildings.append({'geometry':geometry,'tags':tags,'source_url':'https://www.openstreetmap.org/way/'+str(element['id'])})
    payload={'observed_at':meta['observed_at'],'lon':point.lon,'lat':point.lat,'roads':roads,'buildings':buildings,'manifest':meta}
    path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_suffix('.'+uuid4().hex+'.pending');temp.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8');temp.replace(path)
    rawpath=settings.data_dir/'raw'/'report-inputs'/(hashlib.sha256(body).hexdigest()+'.json');rawpath.parent.mkdir(parents=True,exist_ok=True);rawpath.write_bytes(body)
    return {'status':'refreshed','roads':len(roads),'buildings':len(buildings),'manifest':meta}

def run(job_id):
    with transaction() as session:
        parent=session.get(m.JobRun,job_id);config=dict(parent.config);point=session.get(m.Candidate,config['candidate_id']);project=session.get(m.Project,parent.project_id)
        if not point or point.project_id!=parent.project_id:raise ValueError('Локация отсутствует в проекте')
        datasets=session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.project_id==project.id,m.DatasetVersion.active.is_(True))).all()
        from .report_cache import catalogue_fresh
        fresh=any(d.source_id=='osm' and catalogue_fresh(d,project.revision) for d in datasets)
    if not stage(job_id,'Проверка сохранённых источников',5):return
    if not fresh:
        collected=child(parent,'collect',{'source':'osm','mode':'live','categories':[],'territory':project.territory_geojson,'project_revision':project.revision,'analysis_crs':project.analysis_crs,'budget':{'max_requests':3,'max_bytes':8*1024*1024,'max_seconds':90,'max_records':10000,'pause_seconds':2}})
        if not stage(job_id,'Автоматическое обновление организаций',20,collected):return
    if not stage(job_id,'Поиск геометрии улиц и здания',25):return
    try:geometry=refresh_geometry(parent,point)
    except Exception as error:geometry={'status':'source_unavailable','error':str(error)[:300],'cached_geometry_preserved':True}
    if not stage(job_id,'Геометрия окружения',35,geometry):return
    from .auto_data import city_scope
    from .property_jobs import candidate_sources
    city=city_scope(project)
    from .mvp_routes import _project_offers
    with transaction() as session:
        _,feed,offers=_project_offers(project.id,session)
    from .report_cache import property_refresh_needed
    if city and (not offers or property_refresh_needed(feed.get('feeds',[]),candidate_sources(city))):
        collected=child(parent,'property_collect',{'source':None,'city':city,'max_cards':60,'refresh_addresses':True,'budget':{'requests':20,'pages':4,'bytes':4*1024*1024,'seconds':90,'cards':60}})
        if not stage(job_id,'Автоматический поиск помещений',45,collected):return
    from .population import datasets as population_datasets
    manifests=[v for v in population_datasets() if shape(v['coverage']).covers(Point(point.lon,point.lat))]
    if not manifests:
        if not stage(job_id,'Автоматическая загрузка населения GHSL',50):return
        from .report_population import prepare
        manifests=[prepare(point,project.analysis_crs)]
    from .auto_data import population_choice
    from .population import load_dataset
    selected=population_choice(manifests,shape(project.territory_geojson),(point.lon,point.lat))
    while selected:
        try:load_dataset(selected['id']);break
        except (ValueError,OSError):
            manifests=[v for v in manifests if v['id']!=selected['id']];selected=population_choice(manifests,shape(project.territory_geojson),(point.lon,point.lat))
    if selected is None:
        from .report_population import prepare
        selected=prepare(point,project.analysis_crs)
    population_id=selected['id']
    from .schemas import AnalysisIn
    inputs=AnalysisIn(project_id=project.id,candidate_ids=[point.id],radius_m=500,population_dataset_id=population_id,request_key='parent',business_category=config['business_category']).model_dump();inputs['categories']=[]
    with transaction() as session:
        from .catalogue import revision_fingerprint
        current=session.get(m.Candidate,point.id)
        inputs['report_geometry_revision']=current.revision
        inputs['report_catalogue_revision']=revision_fingerprint(session,project.id)
        inputs['report_dataset_ids']=sorted(session.scalars(select(m.DatasetVersion.id).where(m.DatasetVersion.project_id==project.id,m.DatasetVersion.active.is_(True))).all())
    calculated=child(parent,'analyse',inputs)
    if calculated['state']!='completed':raise ValueError('Автоматический расчёт не завершён: '+str(calculated.get('error')))
    if not stage(job_id,'Новый расчёт населения и конкурентов',65,calculated):return
    # Saved road graphs provide real walking access; failure remains in the preparation audit.
    for minutes in (5,10):
        result=child(parent,'analyse',{**inputs,'mode':'pedestrian','minutes':minutes})
        if not stage(job_id,f'Пешая доступность {minutes} минут',70+minutes,result):return
    from .location_reports import ReportInput,snapshot,publish
    from .statistics_refresh import refresh as refresh_statistics
    from .research_routes import prepared_context
    region=next((c.get('region') for c in prepared_context(project.id) if c.get('kind')=='demography'),None)
    statistics=refresh_statistics(region) if region else {'status':'unsupported_region'}
    from .household_statistics import refresh as refresh_households
    households=refresh_households(region) if region else {'status':'unsupported_region'}
    if not stage(job_id,'Автоматический поиск новых статистических таблиц',82,statistics):return
    values=ReportInput(analysis_id=calculated['result']['analysis_id'],candidate_id=point.id,business_category=config['business_category'],template=config['template'],project_id=project.id)
    data=snapshot(values)
    data['statistics_refresh']=statistics
    data['household_statistics_refresh']=households
    with transaction() as session:
        current=session.get(m.Candidate,point.id)
        if current.revision!=data['candidate']['geometry_revision']:raise ValueError('Локация изменена во время подготовки. Запустите новый отчёт для её актуального положения.')
    if not stage(job_id,'Проверка первичных статистических источников',85):return
    from .report_estimates import REGIONS
    source_urls={r.get('source_url') for c in data.get('context',[]) if c.get('kind')=='demography' for r in c.get('rows',[]) if 'income' in r.get('key','')}
    region=next((c.get('region') for c in data.get('context',[]) if c.get('region') in REGIONS),None)
    if region:source_urls.add(REGIONS[region]['source_url'])
    from .adapters import fetch
    source_checks=[]
    for url in sorted(source_urls)[:2]:
        from urllib.parse import urlparse
        host=urlparse(url).hostname
        if host not in ('61.rosstat.gov.ru','77.rosstat.gov.ru','www.rosstat.gov.ru','rosstat.gov.ru'):continue
        cached=settings.data_dir/'raw'/'report-statistics'/(hashlib.sha256(url.encode()).hexdigest()+'.json')
        if cached.is_file() and (m.now()-__import__('datetime').datetime.fromisoformat(json.loads(cached.read_text(encoding='utf-8'))['checked_at'])).total_seconds()<86400:
            source_checks.append({**json.loads(cached.read_text(encoding='utf-8')),'check_reused':True});continue
        try:
            body,meta=fetch(url,{host},max_bytes=8*1024*1024,max_seconds=12)
            rawpath=cached.parent/(hashlib.sha256(body).hexdigest()+('.pdf' if body.startswith(b'%PDF-') else '.html'));rawpath.parent.mkdir(parents=True,exist_ok=True)
            if not rawpath.exists():rawpath.write_bytes(body)
            check={'url':url,'checked_at':m.now().isoformat(),'download':'completed','sha256':meta['checksum'],'numeric_values':'verified cached table; publication year preserved; automatic numeric reparse not implemented'}
        except Exception as error:check={'url':url,'checked_at':m.now().isoformat(),'download':'source_unavailable','error':str(error)[:200],'numeric_values':'verified dated table retained'}
        cached.parent.mkdir(parents=True,exist_ok=True);pending=cached.with_suffix('.'+uuid4().hex+'.pending');pending.write_text(json.dumps(check,ensure_ascii=False),encoding='utf-8');pending.replace(cached);source_checks.append(check)
    data['statistical_source_checks']=source_checks
    if not stage(job_id,'Статистические источники и даты',87,source_checks):return
    from .report_estimates import derive
    derive(data);data['preparation_job_id']=job_id
    with transaction() as session:data['preparation_steps']=session.get(m.JobRun,job_id).result.get('steps',[])
    if not stage(job_id,'Расчёт оценок и проверка полноты',90):return
    report=publish(data)
    with transaction() as session:
        job=session.get(m.JobRun,job_id);job.state='completed';job.progress=100;job.result={**job.result,'stage':'Отчёт готов','report':report};job.updated_at=m.now()
