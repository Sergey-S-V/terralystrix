import csv,hashlib,io,json,logging
from datetime import datetime,timezone,timedelta
from pathlib import Path
from typing import Annotated
from uuid import uuid4
from fastapi import FastAPI,Depends,HTTPException,Query,UploadFile,File,Request
from fastapi.responses import FileResponse,JSONResponse,Response
from fastapi.exceptions import ResponseValidationError
from sqlalchemy import select,func,text
from sqlalchemy.orm import Session as DBSession
from geoalchemy2.shape import from_shape
from shapely.geometry import shape,Point,box,mapping
from .config import settings
from .db import get_session,transaction,engine
from . import models as m,schemas as s
from .geoanalysis import validate_geometry,validate_crs,multi,check_point,feature
from .projects import save_candidate,candidate_dict
from .candidate_position_routes import router as position_router
from .database_reset import router as reset_router
from .collection_progress import router as progress_router
from .catalogue import active_places_query,apply_filter,place_dict,revision_fingerprint
from .jobs import enqueue,queue,execute
from .imports import read_table,validate_rows,safe_csv

app=FastAPI(title='Terralystrix — локальная геоаналитика',version='0.1.0',docs_url='/api/docs',openapi_url='/api/openapi.json')
from .comparison_routes import router as comparison_router
app.include_router(position_router)
app.include_router(reset_router)
app.include_router(progress_router)
app.include_router(comparison_router)
from .matrix_routes import router as matrix_router
app.include_router(matrix_router)
from .profile_routes import router as profile_router
app.include_router(profile_router)
from .economy_routes import router as economy_router
app.include_router(economy_router)
from .workflow_routes import router as workflow_router
app.include_router(workflow_router)
from .change_routes import router as change_router
app.include_router(change_router)
from .routing_routes import router as routing_router
app.include_router(routing_router)
from .mvp_routes import router as mvp_router
app.include_router(mvp_router)
from .research_routes import router as research_router
app.include_router(research_router)
from .property_jobs import router as property_router
app.include_router(property_router)
from .browser_jobs import router as browser_router
app.include_router(browser_router)
from .browser_sweeps import router as browser_sweep_router
app.include_router(browser_sweep_router)
from .entity_resolution import router as identity_router
app.include_router(identity_router)
from .location_reports import router as location_reports_router
app.include_router(location_reports_router)
from .auto_data import router as auto_data_router
app.include_router(auto_data_router)
from .growth_routes import router as growth_router
app.include_router(growth_router)
from .business_routes import router as business_router
app.include_router(business_router)

@app.get('/api/population/datasets')
def population_datasets(session:Annotated[DBSession,Depends(get_session)],project_id:str|None=None):
    from .population import datasets
    from datetime import datetime,timezone
    rows=[]
    for row in datasets():
        observed=row.get('observed_at')
        try: age_days=max(0,(datetime.now(timezone.utc)-datetime.fromisoformat(str(observed).replace('Z','+00:00'))).days) if observed else None
        except (TypeError,ValueError): age_days=None
        rows.append({**row,'freshness_days':age_days,'quality_status':'available' if row.get('coverage') and row.get('raster_checksum') else 'incomplete'})
    if project_id:
        project=get(session,m.Project,project_id);territory=shape(project.territory_geojson)
        rows=[r for r in rows if shape(r['coverage']).intersects(territory)]
    return rows

@app.get('/api/source-health')
def source_health(session:Annotated[DBSession,Depends(get_session)],project_id:str):
    """Return machine-readable health for active project datasets."""
    from .source_quality import assess
    query=select(m.DatasetVersion).where(m.DatasetVersion.project_id==project_id)
    datasets=session.scalars(query).all();result=[]
    for dataset in datasets:
        from geoalchemy2.shape import to_shape
        manifest={**(dataset.manifest or {}),'status':dataset.status,'coverage':(dataset.manifest or {}).get('coverage') or mapping(to_shape(dataset.coverage)),'source':(dataset.manifest or {}).get('source') or dataset.source_id}
        quality=assess(manifest,max_age_days=7,required_fields=('source',))
        result.append({'id':dataset.id,'source_id':dataset.source_id,'status':dataset.status,'active':dataset.active,'created_at':dataset.created_at.isoformat(),'quality':quality})
    return {'project_id':project_id,'sources':result,'usable_active':sum(bool(row['active'] and row['quality']['quality_status']=='available') for row in result)}

def discover_demography_sources(city:str):
    """Find prepared official contexts matching a city without a registry edit."""
    city=(city or '').casefold();result=[]
    prepared=settings.data_dir/'prepared'
    # Контексты обнаруживаются автоматически: новый город не требует
    # добавления имени файла в коде приложения.
    roots=sorted(prepared.glob('context-*.json')) if prepared.is_dir() else []
    for path in roots:
        if not path.is_file():continue
        try: payload=json.loads(path.read_text(encoding='utf-8'))
        except (OSError,ValueError):continue
        if payload.get('kind','demography')!='demography':continue
        from .context_scope import context_matches
        stem=path.stem.removeprefix('context-').removesuffix('-demography')
        if not context_matches(city,payload,stem):continue
        rows=payload.get('rows') if isinstance(payload.get('rows'),list) else []
        declared_households=payload.get('households') if isinstance(payload.get('households'),list) else []
        household_rows=declared_households+[row for row in rows if any(token in str(row.get('key','')).casefold() for token in ('household','домохозя'))]
        observed_at=payload.get('observed_at'); freshness_days=None
        if observed_at:
            try: freshness_days=max(0,(datetime.now(timezone.utc)-datetime.fromisoformat(str(observed_at).replace('Z','+00:00'))).days)
            except (TypeError,ValueError): pass
        quality_status='available_aggregate' if rows or household_rows else 'empty'
        if freshness_days is not None and freshness_days>730: quality_status='stale'
        result.append({'source_id':'rosstat' if 'росстат' in str(payload.get('source','')).casefold() else 'official_statistics','id':path.stem,'source':payload.get('source'),'source_url':payload.get('source_url'),'observed_at':observed_at,'data_epoch':payload.get('data_epoch'),'data_periods':sorted({str(r['period']) for r in [*rows,*household_rows] if r.get('period')}),'freshness_days':freshness_days,'coverage':payload.get('coverage'),'quality_status':quality_status,'household_types_available':bool(household_rows),'household_rows':household_rows,'rows':rows,'quality':payload.get('quality',[])})
    return result

@app.get('/api/demography/sources')
def demography_sources(project_id:str,session:Annotated[DBSession,Depends(get_session)]):
    """Discover prepared official aggregate demographic sources without manual registration."""
    project=session.get(m.Project,project_id)
    if not project: raise HTTPException(404,'Проект не найден')
    result=discover_demography_sources(project.city)
    from .household_statistics import household_basis
    basis=household_basis([r for source in result for r in source['rows']],project.city)
    return {'project_id':project_id,'sources':result,'selected':next((row for row in result if row['household_types_available']),None),'scenario_household_basis':basis,'note':'Агрегаты Росстата сохраняются на исходном территориальном уровне. Они не проецируются на ячейки без геометрии и не заменяют модель GHSL.'}

@app.get('/api/source-events')
def source_events(project_id:str,session:Annotated[DBSession,Depends(get_session)]):
    """Return a single current diagnostic journal for automatic source selection."""
    from .source_quality import assess
    events=[]
    for dataset in session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.project_id==project_id)):
        manifest={**(dataset.manifest or {}),'source':(dataset.manifest or {}).get('source') or dataset.source_id}
        quality=assess(manifest,required_fields=('source',))
        if quality['quality_status']!='available':
            events.append({'kind':'dataset','source_id':dataset.source_id,'version_id':dataset.id,'active':dataset.active,'status':dataset.status,'reasons':quality['reasons'],'freshness_days':quality['freshness_days']})
    project=session.get(m.Project,project_id)
    if project:
        for source in discover_demography_sources(project.city):
            if source.get('coverage') is None:
                events.append({'kind':'demography','source_id':source['source_id'],'status':'aggregate_only','reasons':['coverage_missing','territorial_geometry_missing'],'source':source.get('source')})
    try:
        from .routing_registry import entries,coverage
        territory=shape(project.territory_geojson) if project else None
        for graph in entries():
            if territory is not None and not coverage(graph).intersects(territory):
                events.append({'kind':'routing','source_id':graph.get('id'),'status':'outside_scope','reasons':['coverage_outside_project']})
    except (OSError,ValueError,KeyError):
        events.append({'kind':'routing','source_id':'routing','status':'unavailable','reasons':['registry_unavailable']})
    try:
        from .research_routes import current_gtfs,latest
        feed=current_gtfs(project_id) if project else None
        if not feed:
            historical=latest(project_id,'gtfs') if project else None
            events.append({'kind':'transit','source_id':'gtfs','status':'out_of_date' if historical else 'no_data','reasons':['feed_period_not_current'] if historical else ['gtfs_missing']})
        else:
            data=feed.get('data',{})
    except (OSError,ValueError,KeyError,TypeError):
        events.append({'kind':'transit','source_id':'gtfs','status':'unavailable','reasons':['feed_check_failed']})
    from .context_scope import family
    group=family(project.city) if project else None
    city_slug={'rostov':'rostov','moscow':'moskovsky'}.get(group)
    if city_slug:
        offer_paths=sorted((settings.data_dir/'prepared'/'offers').glob(f'{city_slug}-*-offers.json'))
        if not offer_paths:
            events.append({'kind':'property','source_id':city_slug,'status':'no_data','reasons':['offers_missing']})
        else:
            newest=max(path.stat().st_mtime for path in offer_paths)
            age=max(0,int((datetime.now(timezone.utc).timestamp()-newest)/86400))
            if age>30:events.append({'kind':'property','source_id':city_slug,'status':'stale','reasons':['offers_older_than_30_days'],'freshness_days':age})
    return {'project_id':project_id,'events':events,'count':len(events),'note':'События отражают причины, по которым источник не выбран автоматически; они не превращают отсутствие данных в ноль.'}

@app.get('/api/automation/status')
def automation_status(project_id:str,session:Annotated[DBSession,Depends(get_session)]):
    project=session.get(m.Project,project_id)
    if not project: raise HTTPException(404,'Проект не найден')
    dataset=session.scalar(select(m.DatasetVersion).where(m.DatasetVersion.project_id==project_id,m.DatasetVersion.source_id=='osm',m.DatasetVersion.active.is_(True)).order_by(m.DatasetVersion.created_at.desc()).limit(1))
    job=session.scalar(select(m.JobRun).where(m.JobRun.project_id==project_id,m.JobRun.kind=='collect',m.JobRun.config['source'].astext=='osm').order_by(m.JobRun.created_at.desc()).limit(1))
    now_value=datetime.now(timezone.utc);last=dataset.created_at if dataset else None
    next_at=(last+timedelta(hours=168)) if last else now_value
    return {'project_id':project_id,'source':'osm','interval_hours':168,'automatic':True,'last_dataset_at':last.isoformat() if last else None,'next_check_at':next_at.isoformat(),'latest_job':{'id':job.id,'state':job.state,'created_at':job.created_at.isoformat()} if job else None,'note':'Планировщик проверяет проект каждые 5 минут и создаёт ограниченный сбор только после истечения интервала.'}
SessionDep=Annotated[DBSession,Depends(get_session)]

@app.get('/api/basemaps')
def local_basemaps(session:SessionDep,project_id:str|None=None):
    from .basemaps import available
    return available(get(session,m.Project,project_id) if project_id else None)

@app.get('/api/basemaps/{basemap_id}/tiles.pmtiles')
def basemap_file(basemap_id:str):
    from .basemaps import registered
    row=next((r for r in registered() if r[0]['id']==basemap_id),None)
    if row is None:raise HTTPException(404,'Локальная подложка не найдена')
    return FileResponse(row[1],media_type='application/vnd.pmtiles',headers={'Cache-Control':'public, max-age=31536000, immutable'})

@app.get('/api/routing/status')
def routing_status(session:SessionDep,project_id:str|None=None):
    from .routing import graph_manifest
    from .adapters import AdapterError
    try:
        graph=graph_manifest(project_id)
        coverage=None
        if project_id:
            project=get(session,m.Project,project_id)
            from .geoanalysis import projected
            geographic_coverage=shape(graph['coverage']) if graph.get('coverage') else box(*graph['bbox'])
            if not shape(project.territory_geojson).intersects(geographic_coverage):return {'available':False,'project_id':project_id,'project_coverage_fraction':0,'message':'Для этой рабочей зоны дорожный граф не подготовлен.'}
            territory=projected(shape(project.territory_geojson),project.analysis_crs)
            geometry=projected(geographic_coverage,project.analysis_crs)
            coverage=min(1,territory.intersection(geometry).area/territory.area)
            if coverage<=0:return {'available':False,'project_id':project_id,'project_coverage_fraction':0,'message':'Для этой рабочей зоны дорожный граф не подготовлен. Московский граф здесь не применяется.'}
        return {'available':True,'project_id':project_id,'project_coverage_fraction':coverage,'graph':{k:v for k,v in graph.items() if k!='tiles'}}
    except (AdapterError,ValueError,OSError) as error:
        return {'available':False,'message':str(error) if isinstance(error,AdapterError) else 'Паспорт графа недоступен или некорректен'}

@app.middleware('http')
async def local_origin(request: Request,call_next):
    if request.method not in ('GET','HEAD','OPTIONS') and not request.url.path.startswith('/api/storage/reset') and not request.url.path.endswith('/result'):
        from .database_reset import maintenance
        with DBSession(bind=engine) as session:
            if maintenance(session):return JSONResponse({'detail':'Подготовлен полный сброс. Завершите или отмените его в настройках.'},status_code=503)
    origin=request.headers.get('origin')
    if request.method not in ('GET','HEAD','OPTIONS') and origin:
        from urllib.parse import urlparse
        parsed=urlparse(origin)
        if parsed.scheme!='http' or parsed.hostname not in ('localhost','127.0.0.1') or origin!=str(request.base_url).rstrip('/'):
            return JSONResponse({'detail':'Запрос разрешён только из локального интерфейса'},status_code=403)
    response=await call_next(request)
    if request.method=='GET' and response.status_code<400:
        import re
        from starlette.background import BackgroundTasks
        from .preparation_demand import claim,repair
        matched=re.fullmatch(r'/api/projects/([0-9a-f-]{36})(?:/[^/]+)?',request.url.path)
        pid=request.query_params.get('project_id') or (matched.group(1) if matched else None)
        if pid and claim(pid):
            previous=response.background
            tasks=BackgroundTasks()
            if previous:tasks.add_task(previous)
            tasks.add_task(repair,pid);response.background=tasks
    return response

@app.exception_handler(ValueError)
async def value_error(request,error): return JSONResponse({'detail':str(error)},status_code=422)

@app.exception_handler(ResponseValidationError)
async def invalid_response(request,error):
    logging.getLogger('bestplaces.api').error('response_schema_error path=%s fields=%s',request.url.path,[e['loc'] for e in error.errors()])
    return JSONResponse({'detail':'Ошибка схемы ответа. Диагностика: docker compose logs api'},status_code=500)

def get(session,model,identity):
    item=session.get(model,identity)
    if not item: raise HTTPException(404,'Запись не найдена')
    return item

def project_dict(project):
    return {'id':project.id,'name':project.name,'city':project.city,'territory':project.territory_geojson,'analysis_crs':project.analysis_crs,'categories':project.categories,'view':project.view,'revision':project.revision,'created_at':project.created_at.isoformat()}

def job_dict(job):
    with engine.connect() as connection:
        queue_state=connection.scalar(text('SELECT status FROM procrastinate_jobs WHERE id=:id'),{'id':job.queue_id}) if job.queue_id else None
    diagnostic='Нет подтверждённого прогресса более 30 секунд; worker или шаг требуют проверки. Механизм heartbeat Procrastinate восстановит остановленную работу.' if job.state=='running' and (datetime.now(timezone.utc)-job.updated_at).total_seconds()>30 else None
    if diagnostic and job.kind=='browser_collect' and job.config.get('execution')=='local_chrome':
        diagnostic='Сбор выполняется в локальном Chrome. Проверяйте окно сборщика; при потере соединения повторите запуск вручную.'
    return {k:getattr(job,k) for k in ('id','kind','state','progress','counts','result','last_error','config','cancel_requested','queue_id')}|{'created_at':job.created_at.isoformat(),'updated_at':job.updated_at.isoformat(),'queue_state':queue_state,'diagnostic':diagnostic}

@app.get('/api/health')
def health(session:SessionDep):
    version=session.scalar(text('SELECT PostGIS_Version()'))
    from .installation import summary
    return {'status':'ok','database':'ready','postgis':version,'installation':summary()}

@app.get('/api/projects',response_model=list[s.ProjectOut])
def projects(session:SessionDep):
    return [project_dict(p) for p in session.scalars(select(m.Project).where(m.Project.archived.is_(False)).order_by(m.Project.created_at))]

@app.post('/api/territories/preview',response_model=s.TerritoryDraftOut)
def territory_preview(values:s.TerritoryDraftIn):
    from .territories import draft_territory
    return draft_territory(values)

@app.get('/api/map/russia')
def map_russia():
    from .geoanalysis import russia
    return {'type':'FeatureCollection','features':[feature(russia())]}

@app.post('/api/projects',response_model=s.ProjectOut,status_code=201)
def create_project(values:s.ProjectIn):
    geometry=validate_geometry(values.territory); validate_crs(values.analysis_crs,geometry)
    with transaction() as session:
        project=m.Project(name=values.name,city=values.city,territory_geojson=values.territory,territory=from_shape(multi(geometry),srid=4326),analysis_crs=values.analysis_crs,categories=values.categories)
        session.add(project); session.flush()
        from .project_cache import reuse,research_cache
        reuse(session,project);research_cache(session,project)
        session.add(m.AppSetting(key='auto-data:'+project.id,value={'enabled':True}))
        result=project_dict(project)
    from .preparation import ensure
    ensure(project.id)
    return result

@app.put('/api/projects/{project_id}',response_model=s.ProjectOut)
def update_project(project_id:str,values:s.ProjectIn):
    geometry=validate_geometry(values.territory); validate_crs(values.analysis_crs,geometry)
    repeat_config=None
    with transaction() as session:
        project=get(session,m.Project,project_id)
        changed=any(getattr(project,key)!=getattr(values,key) for key in ('name','city','analysis_crs','categories')) or project.territory_geojson!=values.territory
        if not changed: return project_dict(project)
        for candidate in session.scalars(select(m.Candidate).where(m.Candidate.properties['deleted_at'].astext.is_(None),m.Candidate.project_id==project_id)):
            check_point(candidate.lon,candidate.lat,values.territory)
            if candidate.entrance:
                check_point(candidate.entrance['lon'],candidate.entrance['lat'],values.territory)
        project.name=values.name; project.city=values.city; project.territory_geojson=values.territory
        project.territory=from_shape(multi(geometry),srid=4326); project.analysis_crs=values.analysis_crs; project.categories=values.categories
        project.revision+=1; session.flush(); result=project_dict(project)
        latest=session.scalar(select(m.AnalysisRun).where(m.AnalysisRun.project_id==project_id).order_by(m.AnalysisRun.created_at.desc()).limit(1))
        if latest:
            from .notifications import stale_event
            stale_event(session,project_id)
            existing_ids=set(session.scalars(select(m.Candidate.id).where(m.Candidate.project_id==project_id)))
            candidate_ids=[identity for identity in latest.manifest['parameters']['candidate_ids'] if identity in existing_ids]
            old_polygon=latest.manifest['parameters'].get('polygon')
            if candidate_ids and (not old_polygon or geometry.covers(shape(old_polygon))):
                repeat_config={**latest.manifest['parameters'],'candidate_ids':candidate_ids,'categories':values.categories,'request_key':f'project:{project_id}:revision:{project.revision}:analysis'}
    if repeat_config: enqueue('analyse',repeat_config,project_id)
    from .preparation import ensure
    ensure(project_id)
    return result

@app.put('/api/projects/{project_id}/view')
def save_view(project_id:str,view:dict):
    if len(json.dumps(view))>10000: raise ValueError('Слишком большое представление')
    with transaction() as session: get(session,m.Project,project_id).view=view
    return view

@app.get('/api/projects/{project_id}/deletion-preview')
def deletion_preview(project_id:str,session:SessionDep):
    get(session,m.Project,project_id)
    return {'candidates':session.scalar(select(func.count()).select_from(m.Candidate).where(m.Candidate.project_id==project_id)),'datasets':session.scalar(select(func.count()).select_from(m.DatasetVersion).where(m.DatasetVersion.project_id==project_id)),'analyses':session.scalar(select(func.count()).select_from(m.AnalysisRun).where(m.AnalysisRun.project_id==project_id)),'policy':'Проект будет скрыт из списка. Все данные сохранятся; восстановление через API /restore. Исходники очищаются только явно.'}

@app.delete('/api/projects/{project_id}')
def archive_project(project_id:str):
    with transaction() as session:
        get(session,m.Project,project_id).archived=True
        for job in session.scalars(select(m.JobRun).where(m.JobRun.project_id==project_id,m.JobRun.state.in_(['queued','running','waiting_retry','waiting_user','waiting_browser','waiting_dependency','finalizing']))):
            job.cancel_requested=True
            if job.state not in ('running','finalizing') or job.kind=='browser_sweep':job.state='cancelled'
        activation=session.get(m.AppSetting,'auto-data:'+project_id)
        if activation:activation.value={**activation.value,'enabled':False}
    return {'archived':True,'data_preserved':True,'reuse':'Автоматически при создании покрываемой рабочей зоны'}

@app.post('/api/projects/{project_id}/restore')
def restore_project(project_id:str):
    with transaction() as session:
        get(session,m.Project,project_id).archived=False
        activation=session.get(m.AppSetting,'auto-data:'+project_id)
        if activation:activation.value={**activation.value,'enabled':True}
    from .preparation import ensure
    ensure(project_id,force=True)
    return {'archived':False}

@app.get('/api/settings')
def read_settings(session:SessionDep):
    current=session.get(m.AppSetting,'app')
    size=sum(path.stat().st_size for path in settings.data_dir.rglob('*') if path.is_file())
    database_bytes=session.scalar(text('SELECT pg_database_size(current_database())'))
    disk_free=__import__('shutil').disk_usage(settings.data_dir).free
    return {'config':current.value if current else s.AppSettingsIn().model_dump(),'data_directory':str(settings.data_dir),'database_storage':settings.database_storage,'storage_bytes':size,'database_bytes':database_bytes,'disk_free_bytes':disk_free,'projects':session.scalar(select(func.count()).select_from(m.Project))}

@app.put('/api/settings')
def update_settings(values:s.AppSettingsIn):
    with transaction() as session:
        row=session.get(m.AppSetting,'app')
        if row: row.value=values.model_dump()
        else: session.add(m.AppSetting(key='app',value=values.model_dump()))
    return values

@app.get('/api/projects/{project_id}/candidates',response_model=list[s.CandidateOut])
def candidates(project_id:str,session:SessionDep,as_of:str|None=None,status:str|None=None):
    from .projects import active_candidate_clause
    query=select(m.Candidate).where(m.Candidate.properties['deleted_at'].astext.is_(None),m.Candidate.project_id==project_id,active_candidate_clause()).order_by(m.Candidate.created_at)
    if status: query=query.where(m.Candidate.status==status)
    result=[]
    for candidate in session.scalars(query):
        if as_of and candidate.kind=='own':
            start=candidate.properties.get('valid_from'); end=candidate.properties.get('valid_to')
            if (start and start>as_of) or (end and end<as_of): continue
        result.append(candidate_dict(session,candidate))
    return result

@app.post('/api/projects/{project_id}/candidates',response_model=s.CandidateOut,status_code=201)
def create_candidate(project_id:str,values:s.CandidateIn):
    with transaction() as session:
        project=get(session,m.Project,project_id); candidate,_=save_candidate(session,project,values.model_dump()); result=candidate_dict(session,candidate)
    from .preparation import ensure
    ensure(project_id,candidate.id)
    return result

@app.put('/api/candidates/{candidate_id}',response_model=s.CandidateOut)
def update_candidate(candidate_id:str,values:s.CandidateIn):
    with transaction() as session:
        candidate=get(session,m.Candidate,candidate_id); project=get(session,m.Project,candidate.project_id)
        candidate,_=save_candidate(session,project,values.model_dump(),candidate)
        from .notifications import stale_event
        stale_event(session,project.id)
        result=candidate_dict(session,candidate)
    from .preparation import ensure
    ensure(candidate.project_id,candidate.id)
    return result

@app.delete('/api/candidates/{candidate_id}')
def delete_candidate(candidate_id:str):
    with transaction() as session:
        candidate=get(session,m.Candidate,candidate_id)
        candidate.properties={**candidate.properties,'deleted_at':m.now().isoformat()};candidate.revision+=1
        from .notifications import stale_event
        stale_event(session,candidate.project_id)
        for job in session.scalars(select(m.JobRun).where(m.JobRun.project_id==candidate.project_id,m.JobRun.state.in_(['queued','running','waiting_retry','waiting_browser','waiting_dependency','finalizing']))):
            if job.config.get('candidate_id')==candidate_id or candidate_id in job.config.get('candidate_ids',[]):
                job.cancel_requested=True
                if job.state not in ('running','finalizing'):job.state='cancelled'
    return {'deleted':candidate_id,'data_preserved':True}

@app.post('/api/candidates/{candidate_id}/restore')
def restore_candidate(candidate_id:str):
    with transaction() as session:
        candidate=get(session,m.Candidate,candidate_id)
        candidate.properties={**candidate.properties,'deleted_at':None};candidate.revision+=1
    from .preparation import ensure
    ensure(candidate.project_id,candidate.id)
    return {'restored':candidate_id}

@app.get('/api/projects/{project_id}/deleted-candidates')
def deleted_candidates(project_id:str,session:SessionDep):
    return [candidate_dict(session,c) for c in session.scalars(select(m.Candidate).where(m.Candidate.project_id==project_id,m.Candidate.properties['deleted_at'].astext.is_not(None)))]

@app.get('/api/archived-projects')
def archived_projects(session:SessionDep):
    return [project_dict(p) for p in session.scalars(select(m.Project).where(m.Project.archived.is_(True)))]

@app.post('/api/candidates/{candidate_id}/decisions')
def decision(candidate_id:str,values:s.DecisionIn):
    with transaction() as session:
        candidate=get(session,m.Candidate,candidate_id)
        if values.analysis_id:
            analysis=get(session,m.AnalysisRun,values.analysis_id)
            if analysis.project_id!=candidate.project_id: raise ValueError('Расчёт другого проекта')
        item=m.Decision(candidate_id=candidate_id,project_id=candidate.project_id,state=values.state,comment=values.comment,analysis_id=values.analysis_id)
        session.add(item); candidate.status=values.state; session.flush(); return {'id':item.id}

@app.get('/api/projects/{project_id}/decisions')
def decisions(project_id:str,session:SessionDep):
    return [{'id':d.id,'candidate_id':d.candidate_id,'state':d.state,'comment':d.comment,'analysis_id':d.analysis_id,'created_at':d.created_at.isoformat()} for d in session.scalars(select(m.Decision).where(m.Decision.project_id==project_id).order_by(m.Decision.created_at.desc()))]

@app.post('/api/candidates/{candidate_id}/field-observations')
def add_field_observation(candidate_id:str,values:s.FieldIn):
    datetime.fromisoformat(values.observed_at)
    for identity in values.attachments:
        try: __import__('uuid').UUID(Path(identity).stem)
        except ValueError: raise ValueError('Неверный ID вложения')
        if '/' in identity or '\\' in identity or Path(identity).suffix not in ('.png','.jpg','.pdf') or not (settings.data_dir/'published'/'attachments'/identity).exists():
            raise ValueError('Вложение не найдено')
    with transaction() as session:
        get(session,m.Candidate,candidate_id); item=m.FieldObservation(candidate_id=candidate_id,fields=values.model_dump()); session.add(item); session.flush(); return {'id':item.id}

@app.get('/api/candidates/{candidate_id}/field-observations')
def field_observations(candidate_id:str,session:SessionDep):
    return [{'id':o.id,**o.fields,'source':'manual field observation'} for o in session.scalars(select(m.FieldObservation).where(m.FieldObservation.candidate_id==candidate_id))]

@app.post('/api/imports/preview',response_model=s.PreviewOut)
async def preview_import(file:Annotated[UploadFile,File()]):
    body=await file.read(settings.max_upload_bytes+1)
    if len(body)>settings.max_upload_bytes: raise ValueError('Файл больше 10 МБ')
    extension=Path(file.filename or '').suffix.lower(); columns,rows=read_table(body,extension)
    file_id=str(uuid4()); path=settings.data_dir/'staging'/file_id
    path.write_bytes(body); path.with_suffix('.meta.json').write_text(json.dumps({'extension':extension,'checksum':hashlib.sha256(body).hexdigest(),'columns':columns,'rows':len(rows)}),encoding='utf-8')
    return {'file_id':file_id,'columns':columns,'row_count':len(rows),'preview':rows[:10]}

@app.post('/api/imports/validate')
def validate_import(values:s.ImportConfirm,session:SessionDep):
    project=get(session,m.Project,values.project_id)
    try: __import__('uuid').UUID(values.file_id)
    except ValueError: raise ValueError('Неверный ID файла')
    path=settings.data_dir/'staging'/values.file_id
    if not path.exists(): raise ValueError('Файл предпросмотра не найден')
    meta=json.loads(path.with_suffix('.meta.json').read_text(encoding='utf-8')); _,rows=read_table(path.read_bytes(),meta['extension'])
    valid,errors,warnings=validate_rows(rows,values.mapping,project.territory_geojson,values.kind,values.input_crs,values.coordinate_overrides)
    return {'valid_rows':len(valid),'errors':errors,'warnings':warnings,'preview':valid[:10]}

@app.post('/api/imports',response_model=s.JobOut,status_code=202)
def start_import(values:s.ImportConfirm,session:SessionDep):
    validate_import(values,session)
    return job_dict(enqueue('import',values.model_dump(),values.project_id))

@app.post('/api/collections',response_model=s.JobOut,status_code=202)
def start_collection(values:s.CollectionIn,session:SessionDep):
    requested=values.model_dump()
    previous=session.scalar(select(m.JobRun).where(m.JobRun.request_key==values.request_key))
    if previous:
        old_requested=previous.config.get('requested_config',previous.config)
        if previous.kind!='collect' or s.CollectionIn.model_validate(old_requested).model_dump()!=requested:
            raise ValueError('Ключ уже использован с другими параметрами')
        return job_dict(previous)
    config=dict(requested)
    latest=session.scalar(select(m.AdapterConfig).where(m.AdapterConfig.source_id==values.source,m.AdapterConfig.fields['project_id'].astext==values.project_id).order_by(m.AdapterConfig.version.desc()).limit(1))
    if latest:
        if not latest.enabled: raise ValueError('Источник отключён. Сохранённые наблюдения доступны.')
        config.update(adapter_config_id=latest.id,adapter_config_version=latest.version)
        if 'budget' not in values.model_fields_set: config['budget']=latest.fields['budget']
        for field in ('mode','categories'):
            if field not in values.model_fields_set:config[field]=latest.fields.get(field,config.get(field))
    project=get(session,m.Project,values.project_id)
    config['territory']=project.territory_geojson;config['project_revision']=project.revision
    config['analysis_crs']=project.analysis_crs
    config['requested_config']=requested
    return job_dict(enqueue('collect',config,values.project_id))

@app.get('/api/adapters/{source_id}/configs')
def adapter_configs(source_id:str,project_id:str,session:SessionDep):
    if source_id not in ('osm','vkusvill','overture','alltheplaces'): raise ValueError('Неизвестный источник')
    return [{'id':c.id,'version':c.version,'enabled':c.enabled,'fields':c.fields} for c in session.scalars(select(m.AdapterConfig).where(m.AdapterConfig.source_id==source_id,m.AdapterConfig.fields['project_id'].astext==project_id).order_by(m.AdapterConfig.version.desc()))]

@app.post('/api/adapters/{source_id}/configs')
def configure_adapter(source_id:str,values:s.SourceConfigIn):
    if source_id not in ('osm','vkusvill','overture','alltheplaces'): raise ValueError('Неизвестный источник')
    with transaction() as session:
        get(session,m.Project,values.project_id)
        session.execute(text('SELECT pg_advisory_xact_lock(hashtext(:key))'),{'key':'adapter:'+source_id+':'+values.project_id})
        if not session.get(m.Source,source_id):
            from .extra_catalogues import PASSPORTS
            passport=PASSPORTS.get(source_id)
            session.add(m.Source(id=source_id,name=passport['name'] if passport else 'OpenStreetMap' if source_id=='osm' else 'ВкусВилл',passport=passport or {'status':'configured; probe required','terms_url':'https://www.openstreetmap.org/copyright' if source_id=='osm' else 'https://vkusvill.ru/','cost':'free','license':'ODbL-1.0' if source_id=='osm' else 'website terms','attribution':'© OpenStreetMap contributors' if source_id=='osm' else 'ВкусВилл'})); session.flush()
        previous=session.scalar(select(func.max(m.AdapterConfig.version)).where(m.AdapterConfig.source_id==source_id,m.AdapterConfig.fields['project_id'].astext==values.project_id)) or 0
        old=session.scalar(select(m.AdapterConfig).where(m.AdapterConfig.source_id==source_id,m.AdapterConfig.fields['project_id'].astext==values.project_id).order_by(m.AdapterConfig.version.desc()).limit(1))
        merged=s.SourceConfigIn.model_validate({**({k:v for k,v in old.fields.items() if k!='validation'} if old else {}),**values.model_dump(exclude_unset=True)}).model_dump()
        merged['validation']={'checked_at':m.now().isoformat(),'status':'configuration_valid','network_checked':False,'checks':['Known adapter, supported categories/mode, bounded budgets and schedule; territory comes from project and is frozen per job']}
        entry=m.AdapterConfig(source_id=source_id,version=previous+1,enabled=merged['enabled'],fields=merged)
        session.add(entry); session.flush()
        return {'id':entry.id,'version':entry.version,'enabled':entry.enabled,'fields':entry.fields}

@app.post('/api/analyses',response_model=s.JobOut,status_code=202)
def start_analysis(values:s.AnalysisIn,session:SessionDep):
    project=get(session,m.Project,values.project_id)
    if project.archived:raise HTTPException(404,'Проект удалён')
    for identity in values.candidate_ids:
        candidate=get(session,m.Candidate,identity)
        if candidate.project_id!=project.id or (candidate.properties or {}).get('deleted_at'):raise HTTPException(404,'Выбранная локация удалена или относится к другому проекту')
    requested=values.model_dump()
    if values.profile_version_id:
        from .profile_schemas import ProfileConfiguration
        profile=get(session,m.ProfileVersion,values.profile_version_id)
        if profile.project_id!=values.project_id:raise ValueError('Профиль принадлежит другому проекту')
        if values.polygon:raise ValueError('Профиль задаёт свою зону; очистите произвольный полигон')
        configuration=ProfileConfiguration.model_validate(profile.configuration)
        values=s.AnalysisIn.model_validate({**values.model_dump(),**configuration.zone.model_dump(),'categories':configuration.categories})
    if values.polygon and values.mode!='radius':raise ValueError('Выберите полигон или изохрону отдельно')
    if values.polygon:
        polygon=shape(values.polygon)
        if not polygon.is_valid or polygon.geom_type not in ('Polygon','MultiPolygon') or polygon.is_empty or polygon.has_z: raise ValueError('Некорректный полигон')
        project=get(session,m.Project,values.project_id)
        if not shape(project.territory_geojson).covers(polygon): raise ValueError('Полигон вне территории проекта')
    previous=session.scalar(select(m.JobRun).where(m.JobRun.request_key==values.request_key))
    if previous:
        if previous.kind!='analyse':raise ValueError('Ключ уже использован другим заданием')
        saved=previous.config.get('requested_config')
        if saved is not None:
            same=s.AnalysisIn.model_validate(saved).model_dump()==requested
        else:
            old={k:v for k,v in previous.config.items() if k in s.AnalysisIn.model_fields}
            same=s.AnalysisIn.model_validate(old).model_dump()==values.model_dump()
        if not same:raise ValueError('Ключ уже использован с другими параметрами')
        return job_dict(previous)
    config=values.model_dump()
    if values.mode!='radius':
        from .routing_registry import configured
        config['graph_id']=configured(values.project_id,graph_id=values.graph_id,session=session)['id']
    config['requested_config']=requested
    return job_dict(enqueue('analyse',config,values.project_id))

@app.get('/api/jobs',response_model=list[s.JobOut])
def jobs(session:SessionDep,project_id:str|None=None):
    query=select(m.JobRun).order_by(m.JobRun.created_at.desc()).limit(50)
    if project_id: query=query.where(m.JobRun.project_id==project_id)
    return [job_dict(j) for j in session.scalars(query)]

@app.get('/api/jobs/{job_id}',response_model=s.JobOut)
def job(job_id:str,session:SessionDep): return job_dict(get(session,m.JobRun,job_id))

@app.post('/api/jobs/{job_id}/cancel')
def cancel_job(job_id:str):
    with transaction() as session:
        item=session.scalar(select(m.JobRun).where(m.JobRun.id==job_id).with_for_update())
        if not item: raise HTTPException(404,'Задание не найдено')
        if item.state in ('completed','failed','cancelled','partial','waiting_user'): raise HTTPException(409,'Задание уже остановлено')
        item.cancel_requested=True; item.updated_at=m.now()
        if item.state in ('queued','waiting_retry','waiting_browser','waiting_dependency') or (item.kind=='auto_data' and item.config.get('preparation_version')): item.state='cancelled'
        if item.kind=='auto_data' and item.config.get('preparation_version'):
            phases=session.scalars(select(m.JobRun).where(m.JobRun.config['parent_id'].astext==item.id,m.JobRun.kind=='auto_layer')).all()
            for phase in phases:
                if phase.state in ('queued','running','waiting_dependency','waiting_retry','finalizing'):
                    phase.cancel_requested=True;phase.state='cancelled'
            for child in session.scalars(select(m.JobRun).where(m.JobRun.config['_automatic_parent_id'].astext.in_([p.id for p in phases]),m.JobRun.state.in_(('queued','running','waiting_retry','waiting_browser','finalizing')))):
                child.cancel_requested=True
        if item.kind=='browser_sweep':
            from .browser_sweeps import cancel_children
            cancel_children(session,item)
        if item.state=='cancelled':
            from .notifications import job_event
            job_event(session,item)
    return {'cancel_requested':True}

@app.post('/api/jobs/{job_id}/retry',response_model=s.JobOut)
def retry_job(job_id:str):
    from .db import Session
    with Session() as session:
        record=get(session,m.JobRun,job_id)
        if record.kind=='auto_data' and record.config.get('preparation_version'):
            if record.state not in ('failed','partial','cancelled'):raise ValueError('Повтор доступен только остановленному заданию')
            from .preparation import ensure
            response=ensure(record.project_id,force=True)
            with Session() as current:return job_dict(get(current,m.JobRun,response.get('id',record.id)))
        independent=record.kind=='auto_layer'
    if independent:
        with transaction() as session:
            phase=get(session,m.JobRun,job_id);project=get(session,m.Project,phase.project_id);parent=get(session,m.JobRun,phase.config['parent_id'])
            if project.archived or project.revision!=phase.config['project_revision'] or parent.cancel_requested:raise HTTPException(409,'План остановлен или территория изменилась. Возобновите текущий план проекта.')
            if phase.state not in ('failed','partial','waiting_user'):raise ValueError('Этап уже выполняется или завершён')
            phase.state='queued';phase.cancel_requested=False;phase.last_error=None;phase.queue_id=None;phase.updated_at=m.now()
        from .preparation import publish
        publish(job_id)
        with Session() as session:return job_dict(get(session,m.JobRun,job_id))
    with transaction() as session:
        item=get(session,m.JobRun,job_id)
        if item.state not in ('failed','waiting_user','partial'): raise ValueError('Повтор доступен только остановленному заданию')
        if item.kind=='browser_sweep':raise HTTPException(409,'Используйте кнопку «Продолжить» в панели фонового сбора.')
        if item.kind=='browser_collect':
            from .browser_jobs import cooldown_until
            deadline=cooldown_until(session,item.config.get('execution','server'))
            if deadline:raise HTTPException(429,'Источник попросил паузу. Следующая попытка после '+deadline)
        item.state='queued'; item.cancel_requested=False; item.last_error=None
        item.counts={**item.counts,'attempts':0}; job_id=item.id
        if item.kind=='browser_collect' and item.config.get('execution')=='local_chrome':
            item.state='waiting_browser';item.progress=0;item.result={};item.updated_at=m.now();return job_dict(item)
    with queue.open(): queue_id=execute.defer(job_id=job_id)
    with transaction() as session:
        item=get(session,m.JobRun,job_id); item.queue_id=queue_id; return job_dict(item)

@app.get('/api/datasets',response_model=list[s.DatasetOut])
def datasets(session:SessionDep,project_id:str):
    result=[]
    for d in session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.project_id==project_id).order_by(m.DatasetVersion.created_at.desc())):
        raw=d.manifest.get('raw_ref');available=bool(raw and (settings.data_dir/raw).is_file())
        result.append({'id':d.id,'source_id':d.source_id,'active':d.active,'status':d.status,'manifest':d.manifest,'created_at':d.created_at.isoformat(),'raw_available':available,'replay_note':'Исходный ответ доступен для повторного разбора.' if available else 'Исходный файл недоступен для повторного разбора. Опубликованные наблюдения, сохранённые расчёты и отчёты сохраняются.'})
    return result

@app.get('/api/sources')
def sources(session:SessionDep): return [{'id':s.id,'name':s.name,'passport':s.passport} for s in session.scalars(select(m.Source))]

@app.get('/api/places',response_model=s.PlacePage)
def places(session:SessionDep,project_id:str,bbox:str,category:str|None=None,source:str|None=None,search:str|None=None,max_age_days:int|None=Query(default=None,ge=0),status:str|None=None,marked:bool=False,lon:float|None=None,lat:float|None=None,radius_m:float|None=Query(default=None,gt=0,le=20000),cursor:str|None=None,limit:int=Query(default=500,ge=1,le=1000)):
    bounds=[float(v) for v in bbox.split(',')]
    if len(bounds)!=4 or not all(__import__('math').isfinite(x) for x in bounds): raise ValueError('bbox: west,south,east,north')
    if not(-180<=bounds[0]<bounds[2]<=180 and -90<=bounds[1]<bounds[3]<=90): raise ValueError('Некорректный bbox')
    query=apply_filter(active_places_query(project_id),category=category,source=source,search=search,max_age_days=max_age_days,status=status,marked=marked,lon=lon,lat=lat,radius_m=radius_m)
    query=query.where(func.ST_Intersects(m.CanonicalPlace.point,from_shape(box(*bounds),srid=4326)))
    if cursor: query=query.where(m.CanonicalPlace.id>cursor)
    found=session.scalars(query.distinct().order_by(m.CanonicalPlace.id).limit(limit+1)).all()
    from .categories import selection, matches
    selected=selection(category)
    if selected:
        # Scan bounded ordered batches so fine filters preserve pagination and old data.
        records=[]; last_cursor=cursor; scanned=0; more=False
        while scanned<10000:
            # Reissue with an explicit limit; never materialize an unbounded catalogue.
            page_query=query.where(m.CanonicalPlace.id>last_cursor) if last_cursor else query
            batch=session.scalars(page_query.distinct().order_by(m.CanonicalPlace.id).limit(500)).all()
            if not batch:break
            for place in batch:
                scanned+=1;last_cursor=place.id;row=place_dict(place)
                if matches(row,selected):records.append(row)
                if len(records)>limit:break
            if len(records)>limit:more=True;break
            if len(batch)<500:break
        if scanned>=10000:more=True
        records=records[:limit]
        next_cursor=records[-1]['id'] if more and records else last_cursor if more else None
    else:
        more=len(found)>limit; found=found[:limit]; records=[place_dict(p) for p in found]
        next_cursor=found[-1].id if more else None
    return {'records':records,'next_cursor':next_cursor,'limited':more,'geojson':{'type':'FeatureCollection','features':[feature(Point(p['lon'],p['lat']),p,p['id']) for p in records]}}

@app.get('/api/places/{place_id}/observations')
def observations(place_id:str,session:SessionDep):
    place=get(session,m.CanonicalPlace,place_id)
    items=session.scalars(select(m.SourceObservation).join(m.PlaceLink,m.PlaceLink.observation_id==m.SourceObservation.id).where(m.PlaceLink.place_id==place_id).order_by(m.SourceObservation.created_at.desc())).all()
    return {'canonical':place_dict(place),'observations':[{'id':o.id,'source_id':o.source_id,'dataset_id':o.dataset_id,'fields':o.fields,'payload_hash':o.payload_hash} for o in items],'field_choices':[{'fields':c.fields,'observation_id':c.observation_id,'rule':c.rule,'created_at':c.created_at.isoformat()} for c in session.scalars(select(m.FieldChoice).where(m.FieldChoice.place_id==place_id))]}

@app.get('/api/places/{place_id}/merge-options')
def merge_options(place_id:str,session:SessionDep,search:str=Query(default='',max_length=100)):
    from .merge_options import options
    return options(session,get(session,m.CanonicalPlace,place_id),search)

@app.put('/api/places/{place_id}/correction')
def correction(place_id:str,fields:dict,session:SessionDep):
    allowed={'name','address','lon','lat','phone','website','opening_hours','mark'}
    if not fields or set(fields)-allowed: raise ValueError('Неизвестные или пустые поля исправления')
    if ('lon' in fields)!=('lat' in fields): raise ValueError('Исправьте обе координаты вместе')
    if len(json.dumps(fields))>10000: raise ValueError('Слишком большое исправление')
    for key in ('address','phone','website','opening_hours','mark'):
        if key in fields and fields[key] is not None and (not isinstance(fields[key],str) or len(fields[key])>2000):
            raise ValueError('Поле '+key+' должно быть строкой до 2000 знаков либо пустым')
    with transaction() as tx:
        from .entity_resolution import lock_place,reconcile_project
        lock_place(tx,place_id)
        place=get(tx,m.CanonicalPlace,place_id)
        if tx.scalar(select(m.PlaceMerge).where(m.PlaceMerge.secondary_id==place_id,m.PlaceMerge.active.is_(True))):
            raise HTTPException(409,'Исправьте основной объект или сначала отмените объединение.')
        if 'lon' in fields:
            coordinates=s.ConfirmedCoordinate.model_validate({'lon':fields['lon'],'lat':fields['lat']})
            lon,lat=coordinates.lon,coordinates.lat
            project=get(tx,m.Project,place.project_id)
            check_point(lon,lat,project.territory_geojson)
            fields.update(lon=lon,lat=lat); place.point=from_shape(Point(lon,lat),srid=4326)
        if 'name' in fields:
            if not isinstance(fields['name'],str) or not fields['name'].strip() or len(fields['name'])>300: raise ValueError('Некорректное название')
            place.name=fields['name']
        place.overrides={**place.overrides,**fields}; place.revision+=1
        tx.add(m.FieldChoice(place_id=place_id,observation_id=None,fields=fields,rule='manual'))
        reconcile_project(tx,place.project_id,auto=False)
        return place_dict(place)

@app.post('/api/places/{primary_id}/merge')
def merge_places(primary_id:str,secondary_id:str):
    if primary_id==secondary_id: raise ValueError('Нельзя объединить объект с собой')
    with transaction() as session:
        from .entity_resolution import lock_place,reconcile_project
        lock_place(session,primary_id)
        primary=get(session,m.CanonicalPlace,primary_id); secondary=get(session,m.CanonicalPlace,secondary_id)
        if primary.project_id!=secondary.project_id: raise ValueError('Объекты разных проектов не объединяются')
        if session.scalar(select(m.PlaceMerge).where(m.PlaceMerge.active.is_(True),__import__('sqlalchemy').or_(m.PlaceMerge.secondary_id==primary_id,m.PlaceMerge.primary_id==secondary_id))):
            raise ValueError('Сначала отмените вложенное объединение')
        from geoalchemy2.shape import to_shape
        from pyproj import Geod
        a,b=to_shape(primary.point),to_shape(secondary.point)
        _,_,distance=Geod(ellps='WGS84').inv(a.x,a.y,b.x,b.y)
        if distance>500: raise ValueError('Объекты дальше 500 м; подтвердите координаты до объединения')
        previous=session.scalar(select(m.PlaceMerge).where(m.PlaceMerge.secondary_id==secondary_id))
        if previous and previous.active: raise ValueError('Второй объект уже объединён')
        entry=previous or m.PlaceMerge(primary_id=primary_id,secondary_id=secondary_id,audit=[])
        entry.primary_id=primary_id; entry.active=True; entry.audit=entry.audit+[{'action':'merge','at':m.now().isoformat(),'primary_id':primary_id,'secondary_id':secondary_id,'distance_m':distance}]
        session.add(entry)
        session.execute(__import__('sqlalchemy').update(m.PlaceLink).where(m.PlaceLink.place_id==secondary_id).values(place_id=primary_id))
        primary.revision+=1
        session.add(m.FieldChoice(place_id=primary_id,observation_id=None,fields={'secondary_id':secondary_id,'selected_fields':'primary representation retained'},rule='manual_merge'))
        reconcile_project(session,primary.project_id,auto=False)
    return {'primary_id':primary_id,'secondary_id':secondary_id,'merged':True,'rule':'explicit user confirmation; primary fields retained'}

@app.delete('/api/places/{place_id}/correction')
def reset_correction(place_id:str):
    with transaction() as session:
        from .entity_resolution import lock_place,reconcile_project
        lock_place(session,place_id)
        place=get(session,m.CanonicalPlace,place_id)
        fields=dict(place.overrides); place.overrides={}; place.revision+=1
        place.name=place.fields['name']; place.categories=place.fields['categories']
        place.point=from_shape(Point(place.fields['lon'],place.fields['lat']),srid=4326)
        session.add(m.FieldChoice(place_id=place_id,observation_id=None,fields={k:'return_to_source' for k in fields},rule='manual_reset'))
        reconcile_project(session,place.project_id,auto=False)
    return {'reset':place_id}

@app.post('/api/places/{secondary_id}/unmerge')
def unmerge_places(secondary_id:str):
    with transaction() as session:
        from .entity_resolution import lock_place,reconcile_project
        lock_place(session,secondary_id)
        entry=session.scalar(select(m.PlaceMerge).where(m.PlaceMerge.secondary_id==secondary_id,m.PlaceMerge.active.is_(True)))
        if not entry: raise ValueError('Объединение не найдено')
        secondary=get(session,m.CanonicalPlace,secondary_id); source,_,external=secondary.source_key.split(':',2)
        observation_ids=select(m.SourceObservation.id).join(m.DatasetVersion,m.DatasetVersion.id==m.SourceObservation.dataset_id).where(m.DatasetVersion.project_id==secondary.project_id,m.SourceObservation.source_id==source,m.SourceObservation.external_id==external)
        session.execute(__import__('sqlalchemy').update(m.PlaceLink).where(m.PlaceLink.observation_id.in_(observation_ids)).values(place_id=secondary_id))
        entry.active=False; entry.audit=entry.audit+[{'action':'unmerge','at':m.now().isoformat()}]
        get(session,m.CanonicalPlace,entry.primary_id).revision+=1; secondary.revision+=1
        reconcile_project(session,secondary.project_id,auto=False)
    return {'unmerged':secondary_id}

def analysis_dict(session,analysis,summary=False):
    project=get(session,m.Project,analysis.project_id)
    source_ids=analysis.manifest['parameters'].get('source_ids',[])
    dataset_query=select(m.DatasetVersion.id).where(m.DatasetVersion.project_id==project.id,m.DatasetVersion.active.is_(True))
    if source_ids: dataset_query=dataset_query.where(m.DatasetVersion.source_id.in_(source_ids))
    active=sorted(session.scalars(dataset_query))
    expected=sorted(d['id'] for d in analysis.manifest['dataset_versions'])
    stale=active!=expected or project.revision!=analysis.manifest['project_revision']
    if analysis.manifest.get('graph_version'):
        from .routing_registry import configured
        from .adapters import AdapterError
        try:stale=stale or configured(project.id,session=session)['id']!=analysis.manifest['graph_version']
        except (OSError,ValueError,KeyError,AdapterError):stale=True
    if analysis.manifest.get('population_dataset'):
        from .population import load_dataset
        try:
            raster_manifest,_=load_dataset(analysis.manifest['population_dataset']['id'])
            stale=stale or raster_manifest!=analysis.manifest['population_dataset']
        except (OSError,ValueError,KeyError):stale=True
    from .projects import own_network_fingerprint
    from .analyses import ALGORITHM_VERSION
    from .categories import SIGNATURE as category_signature
    stale=stale or analysis.manifest.get('category_registry_signature')!=category_signature or analysis.manifest.get('algorithm_version')!=ALGORITHM_VERSION or analysis.manifest.get('own_network_fingerprint')!=own_network_fingerprint(session,project.id)
    manual_revision=revision_fingerprint(session,project.id,source_ids)
    if analysis.manifest.get('manual_revision')!=manual_revision: stale=True
    for row in analysis.result['candidates']:
        candidate=session.get(m.Candidate,row['candidate']['id'])
        if not candidate or candidate.revision!=row['candidate']['geometry_revision']: stale=True
    result=analysis.result
    if summary:
        result={**result,'candidates':[{k:v for k,v in row.items() if k!='found'} for row in result['candidates']]}
        overlaps=result.get('intersections')
        if overlaps:
            result['intersections']={**overlaps,'pairs':[{k:v for k,v in row.items() if k!='geometry'} for row in overlaps['pairs']],'overlap_with_other_zones':[{k:v for k,v in row.items() if k!='geometry'} for row in overlaps['overlap_with_other_zones']],'all_zones_union':{k:v for k,v in overlaps['all_zones_union'].items() if k!='geometry'}}
    return {'id':analysis.id,'manifest':analysis.manifest,'result':result,'stale':stale,'created_at':analysis.created_at.isoformat()}

@app.get('/api/analyses',response_model=list[s.AnalysisOut])
def analyses(session:SessionDep,project_id:str,limit:int=Query(20,ge=1,le=100),offset:int=Query(0,ge=0)):
    return [analysis_dict(session,a,summary=True) for a in session.scalars(select(m.AnalysisRun).where(m.AnalysisRun.project_id==project_id).order_by(m.AnalysisRun.created_at.desc(),m.AnalysisRun.id.desc()).offset(offset).limit(limit))]

@app.get('/api/analyses/{analysis_id}',response_model=s.AnalysisOut)
def analysis(analysis_id:str,session:SessionDep): return analysis_dict(session,get(session,m.AnalysisRun,analysis_id))

@app.post('/api/reports',response_model=s.ReportOut)
def report(analysis_id:str):
    from .reports import render_report
    with transaction() as session:
        result=render_report(session,get(session,m.AnalysisRun,analysis_id)); return {'id':result.id,'analysis_id':result.analysis_id,'files':{name:f'/api/reports/{result.id}/{name}' for name in result.files}}

@app.get('/api/reports',response_model=list[s.ReportOut])
def saved_reports(project_id:str,session:SessionDep):
    rows=session.scalars(select(m.ReportSnapshot).join(m.AnalysisRun,m.AnalysisRun.id==m.ReportSnapshot.analysis_id).where(m.AnalysisRun.project_id==project_id).order_by(m.ReportSnapshot.created_at.desc()).limit(100))
    return [{'id':r.id,'analysis_id':r.analysis_id,'files':{name:f'/api/reports/{r.id}/{name}' for name in r.files}} for r in rows]

@app.post('/api/attachments')
async def upload_attachment(file:Annotated[UploadFile,File()]):
    body=await file.read(3*1024*1024+1)
    if len(body)>3*1024*1024: raise ValueError('Вложение больше 3 МБ')
    extension='.png' if body.startswith(b'\x89PNG\r\n\x1a\n') else '.jpg' if body.startswith(b'\xff\xd8\xff') else '.pdf' if body.startswith(b'%PDF-') else None
    if not extension: raise ValueError('Разрешены PNG, JPEG и PDF')
    identity=str(uuid4())+extension
    folder=settings.data_dir/'published'/'attachments'; folder.mkdir(parents=True,exist_ok=True)
    (folder/identity).write_bytes(body)
    return {'id':identity,'url':'/api/attachments/'+identity}

@app.get('/api/attachments/{identity}')
def attachment(identity:str):
    try: __import__('uuid').UUID(Path(identity).stem)
    except ValueError: raise HTTPException(404,'Вложение не найдено')
    if Path(identity).suffix not in ('.png','.jpg','.pdf'): raise HTTPException(404,'Вложение не найдено')
    path=settings.data_dir/'published'/'attachments'/identity
    if not path.exists(): raise HTTPException(404,'Вложение не найдено')
    return FileResponse(path,filename=identity,headers={'Content-Security-Policy':"default-src 'none'"})

@app.get('/api/reports/{report_id}/{filename}')
def report_file(report_id:str,filename:str,session:SessionDep):
    report=get(session,m.ReportSnapshot,report_id)
    if filename not in report.files: raise HTTPException(404,'Файл отчёта не найден')
    path=(settings.data_dir/report.files[filename]).resolve()
    if not path.is_relative_to((settings.data_dir/'reports').resolve()) or not path.exists(): raise HTTPException(404,'Файл отчёта недоступен')
    return FileResponse(path,media_type='text/html' if filename.endswith('.html') else None,filename=None if filename.endswith('.html') else filename,headers={'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; img-src data:"})

@app.get('/api/exports/candidates')
def export_candidates(session:SessionDep,project_id:str,format:str='geojson'):
    rows=candidates(project_id,session)
    if format=='geojson': return {'type':'FeatureCollection','features':[feature(Point(c['lon'],c['lat']),{k:v for k,v in c.items() if k not in ('lon','lat')},c['id']) for c in rows]}
    if format!='csv': raise ValueError('Формат: CSV или GeoJSON')
    output=io.StringIO(newline=''); writer=csv.writer(output)
    columns=['id','external_id','name','address','lon','lat','kind','coordinate_source','observed_at','created_at','rent_rub','rent_unit','rent_period','area_m2','source_url','available_on','revision']
    writer.writerow(columns)
    for candidate in rows:
        fields={**candidate,**(candidate.get('premises') or {})}; writer.writerow([safe_csv(fields.get(c)) for c in columns])
    return Response('\ufeff'+output.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="candidates.csv"'})

@app.get('/api/storage/cleanup-preview')
def cleanup_preview(session:SessionDep,older_days:int=Query(default=90,ge=0,le=3650)):
    from .storage import preview
    return preview(session,older_days)

@app.post('/api/storage/delete-files')
def cleanup_files(paths:list[str],confirmation_hash:str,older_days:int=Query(default=90,ge=0,le=3650)):
    from .storage import delete_selected
    with transaction() as session: return delete_selected(session,paths,confirmation_hash,older_days)
