"""Automatic, versioned business maps over existing source snapshots."""
import json
import os
import math
import time
from uuid import uuid4
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from shapely.geometry import shape
from . import models as m
from .db import Session, transaction
from .config import settings
from .business_opportunities import VERSION, calculate, digest
from .business_evidence import business_today

router=APIRouter(prefix='/api/business-opportunities',tags=['Automatic business opportunities'])
ACTIVE=('queued','running','waiting_retry','finalizing')
class CalculationCancelled(Exception):pass


def project(pid):
    with Session() as session:
        p=session.get(m.Project,pid)
        if not p or p.archived:raise HTTPException(404,'Рабочая зона не найдена')
        return p


def signature(p):
    """Cheap polling signature; actual inputs also get their own content hash."""
    with Session() as session:
        from .catalogue import usable_dataset_ids
        datasets=session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.id.in_(usable_dataset_ids(session,p.id)))).all()
        # Corrections change canonical updated_at without replacing source datasets.
        from .catalogue import active_places_query
        places=session.scalars(active_places_query(p.id,None,usable_dataset_ids(session,p.id)).distinct().limit(10001)).all()
        place_versions=sorted((r.id,r.revision,digest(r.fields),digest(r.overrides)) for r in places)
    prepared=settings.data_dir/'prepared'
    paths=list(prepared.glob('context-*.json'))+list((prepared/'offers').glob('*.json'))+list((prepared/'research'/p.id).glob('*/*.meta.json'))+list((settings.data_dir/'published'/'population').glob('*.manifest.json'))
    legacy=prepared/'rostov-offers.json'
    if legacy.exists():paths.append(legacy)
    from .categories import SIGNATURE as category_signature
    from .economic_parameters import stale as parameters_stale
    return digest(dict(version=VERSION,category_registry_signature=category_signature,economic_parameters_due=parameters_stale(p.id),project=p.id,revision=p.revision,territory=p.territory_geojson,date=business_today().isoformat(),
                       datasets=sorted((d.id,str(d.created_at)) for d in datasets),places=place_versions,
                       files=sorted((str(f.relative_to(settings.data_dir)),f.stat().st_mtime_ns,f.stat().st_size) for f in paths if f.is_file())))


def target(pid,horizon):return settings.data_dir/'prepared'/'business'/pid/f'{horizon}.json'


def read(pid,horizon,expanded=True):
    path=target(pid,horizon)
    try:
        result=json.loads(path.read_text(encoding='utf-8'))
        from .business_payload import expand
        return expand(result) if expanded else result
    except (FileNotFoundError,json.JSONDecodeError):return None


def population_snapshot(p,manifests,loader):
    from .auto_data import population_choice
    territory=shape(p.territory_geojson);remaining=list(manifests);checks=[]
    for _ in range(len(remaining)):
        candidate=population_choice(remaining,territory)
        if not candidate:break
        try:
            population=loader(p.id,candidate['id'])['population']
            if not isinstance(population,dict):raise ValueError('Некорректный ответ растра населения')
            features=population.get('features')
            usable=population.get('status') in ('available','partial','incomplete') and isinstance(features,list) and any(
                type(f.get('properties',{}).get('people')) in (int,float)
                and math.isfinite(f['properties']['people']) and f['properties']['people']>=0
                and type(f.get('properties',{}).get('valid_area_m2')) in (int,float)
                and math.isfinite(f['properties']['valid_area_m2']) and f['properties']['valid_area_m2']>0
                for f in features if isinstance(f,dict) and isinstance(f.get('properties'),dict))
            if not usable:raise ValueError('Растр не дал валидного населения; NoData не считается нулём')
            fraction=(population.get('summary') or {}).get('valid_coverage_fraction')
            if fraction is not None and (type(fraction) not in (int,float) or not math.isfinite(fraction) or fraction<.6):
                raise ValueError('Валидное население покрывает менее 60% зоны; проверяется другой растр')
            checks.append({'dataset_id':candidate['id'],'status':population['status']})
            return population,candidate,checks
        except (ValueError,OSError,HTTPException,TypeError,KeyError) as error:
            checks.append({'dataset_id':candidate['id'],'status':'rejected','reason':str(error)[:300]})
            remaining=[r for r in remaining if r['id']!=candidate['id']]
    return {'features':[],'status':'unavailable'},None,checks


def inputs(p):
    from .mvp_routes import _project_places,_project_offers,overlays
    from .population import datasets
    from .research_routes import prepared_context,latest,current_gtfs
    from .statistics_periods import period_order
    territory=shape(p.territory_geojson)
    with Session() as session:
        places,incomplete=_project_places(session,p.id,territory)
        _,metadata,offers=_project_offers(p.id,session)
    population,manifest,checks=population_snapshot(p,datasets(),overlays)
    contexts=prepared_context(p.id)
    from .auto_data import city_scope
    region={'rostov':'Rostov','moskovsky':'Moscow'}.get(city_scope(p))
    if region and not any(c.get('region')==region for c in contexts):
        contexts.append({'kind':'demography','region':region,'rows':[],'note':'Возрастной профиль из проверенной исходной региональной таблицы 2024; доход автоматически собирается отдельно'})
    demographic=latest(p.id,'demography')
    rows=[r for c in contexts if c.get('kind')=='demography' for r in c.get('rows',[])]
    if demographic and isinstance(demographic.get('data'),list):rows+=demographic['data']
    from .business_evidence import select_indicator,rental_inputs
    def indicator(key):return select_indicator(rows,key,region,business_today())
    eligible_rents,rental_rejections=rental_inputs(offers,business_today())
    construction=[r for c in contexts if c.get('kind')=='construction' for r in c.get('rows',[])]
    for kind in ('construction','construction_public'):
        row=latest(p.id,kind)
        if row and isinstance(row.get('data'),list):construction+=row['data']
    flow=latest(p.id,'footfall');footfall=flow.get('data',[]) if flow else []
    labour=latest(p.id,'labour');environment=latest(p.id,'local_environment');networks=latest(p.id,'network_conditions');economics=latest(p.id,'economic_parameters')
    gtfs=current_gtfs(p.id);stops=list((gtfs or {}).get('data',{}).get('stops',{}).values())
    from .household_statistics import household_basis
    return dict(territory=p.territory_geojson,crs=p.analysis_crs,today=business_today().isoformat(),population=population,
        places=places,catalogue_incomplete=incomplete,offers=offers,construction=construction,footfall=footfall,transit=stops,
        labour=(labour or {}).get('data',[]),environment=(environment or {}).get('data',[]),network_conditions=(networks or {}).get('data',[]),
        economic_parameters=(economics or {}).get('data',{}),
        household_basis=household_basis(rows,p.city),
        income=indicator('per_capita_income'),salary=indicator('average_wage'),expenditure=indicator('consumer_expenditure'),contexts=contexts,
        evidence=dict(population_dataset=manifest,population_checks=checks,organisation_count=len(places),catalogue_incomplete=incomplete,
            rental_count=len(eligible_rents),rental_rejections=rental_rejections,property_feeds=metadata.get('feeds'),
            footfall_version=flow.get('id') if flow else None,gtfs_version=gtfs.get('id') if gtfs else None,
            construction_rows=len(construction),labour_version=(labour or {}).get('id'),environment_version=(environment or {}).get('id'),network_conditions_version=(networks or {}).get('id'),real_world_catalogue_completeness='unknown'))


class Prepare(BaseModel):
    model_config=ConfigDict(extra='forbid')
    project_id:str
    horizon_years:int=Field(0,ge=0,le=3)


@router.get('')
def status(project_id:str,horizon_years:int=0,compact:bool=False):
    if horizon_years not in range(4):raise HTTPException(422,'Горизонт: от 0 до 3 лет')
    p=project(project_id);result=read(p.id,horizon_years,expanded=not compact)
    if compact and result:
        from .business_payload import compact as pack
        result=pack(result)
    with Session() as session:
        jobs=session.scalars(select(m.JobRun).where(m.JobRun.project_id==p.id,m.JobRun.kind=='business_opportunities').order_by(m.JobRun.created_at.desc()).limit(12)).all()
        job=next((j for j in jobs if j.config.get('horizon_years')==horizon_years),None)
        queue_busy=bool(job and job.state=='queued' and session.scalar(select(m.JobRun.id).where(m.JobRun.state=='running',m.JobRun.id!=job.id).limit(1)))
    # While collecting, changes do not hide the previous map.
    sig=signature(p);stale=bool(result and result.get('signature')!=sig)
    from .automatic_retry import business_retry
    can_retry,retry_at=business_retry(job,jobs,sig,m.now())
    counts=job.counts if job else {}
    if job and job.state in ACTIVE and not counts.get('category_states'):
        from .business_models import PROFILES
        counts={**counts,'category_states':{key:{'label':row['label'],'state':'queued','cells_done':0,'cells_total':None} for key,row in PROFILES.items()}}
    return dict(result=result,stale=stale,can_auto_retry=can_retry,automatic_retry_at=retry_at.isoformat() if retry_at else None,
                queue_wait_reason='Обработчик занят другой задачей сбора или расчёта; эта задача запустится автоматически.' if queue_busy else None,
                job=dict(id=job.id,state=job.state,counts=counts,error=job.last_error) if job else None)


@router.post('/prepare',status_code=202)
def prepare(values:Prepare):
    p=project(values.project_id)
    from .auto_data import request
    from .jobs import enqueue
    # Activate existing automatic preparation, no manual sources required.
    request(p.id)
    with transaction() as session:
        session.execute(text('SELECT pg_advisory_xact_lock(hashtext(:key))'),{'key':'business-map:'+p.id})
        jobs=session.scalars(select(m.JobRun).where(m.JobRun.project_id==p.id,m.JobRun.kind=='business_opportunities').order_by(m.JobRun.created_at.desc()).limit(12)).all()
        active=next((j for j in jobs if j.state in ACTIVE and j.config.get('horizon_years')==values.horizon_years),None)
        if active:return dict(id=active.id,state=active.state,reused=True)
    sig=signature(p);cached=read(p.id,values.horizon_years,expanded=False)
    if cached and cached.get('signature')==sig:return dict(state='completed',reused=True)
    previous=next((j for j in jobs if j.config.get('signature')==sig and j.config.get('horizon_years')==values.horizon_years),None)
    suffix=previous.id if previous and previous.state in ('failed','cancelled') else 'first'
    job=enqueue('business_opportunities',dict(project_id=p.id,revision=p.revision,signature=sig,horizon_years=values.horizon_years,
        request_key=f'business:{p.id}:{sig}:{values.horizon_years}:{suffix}'),p.id)
    return dict(id=job.id,state=job.state,reused=False)


def run(job_id):
    with transaction() as session:
        job=session.get(m.JobRun,job_id)
        if not job:return
        p=session.get(m.Project,job.project_id)
        if job.cancel_requested or not p or p.archived:
            job.state='cancelled';job.updated_at=m.now();return
        config=job.config
    from .business_models import PROFILES
    states={key:{'label':row['label'],'state':'queued','cells_done':0,'cells_total':None} for key,row in PROFILES.items()}
    counts={'phase':'parameters','categories_total':len(states),'category_states':states,'cells_done':0,'cells_total':None}
    last_flush=0.0
    def flush(force=False):
        nonlocal last_flush
        if not force and time.monotonic()-last_flush<1:return
        last_flush=time.monotonic()
        with transaction() as session:
            job=session.get(m.JobRun,job_id);current=session.get(m.Project,p.id)
            if not job or job.cancel_requested or not current or current.archived or current.revision!=config['revision']:raise CalculationCancelled()
            job.counts=json.loads(json.dumps(counts,ensure_ascii=False));job.progress=round(95*counts['cells_done']/max(counts['cells_total'] or 1,1));job.updated_at=m.now()
    def category_progress(key,done,total,state,row):
        current=states[key]
        current.update(state=state,cells_done=done,cells_total=total or None)
        if state=='parameters_ready':
            current.update(parameters=row['state'],source_count=len({r['provider_id'] for r in row.get('sources',[])}),reason='; '.join(row.get('missing',[])),website_candidates=row.get('website_candidates',0))
        flush()
    def progress(done,total):
        counts.update(phase='calculation',cells_done=done,cells_total=total)
        flush()
    try:
        flush(True)
        data=inputs(p)
        from .economic_parameters import refresh
        refresh(p,data['places'],category_progress)
        flush(True)
        # Newly persisted parameters participate in the signature and input hash.
        sig=signature(p);data=inputs(p)
        result=calculate(data,config['horizon_years'],progress,category_progress)
    except CalculationCancelled:
        with transaction() as session:
            job=session.get(m.JobRun,job_id)
            if job:job.state='cancelled';job.updated_at=m.now()
        return
    result.update(signature=sig,project_id=p.id,project_revision=p.revision)
    with transaction() as session:
        session.execute(text('SELECT pg_advisory_xact_lock(1001)'))
        from .database_reset import maintenance
        job=session.get(m.JobRun,job_id);current=session.get(m.Project,p.id)
        if not job or maintenance(session):return
        if job.cancel_requested or not current or current.archived or current.revision!=config['revision']:
            job.state='cancelled';return
        path=target(p.id,config['horizon_years']);path.parent.mkdir(parents=True,exist_ok=True)
        pending=path.with_suffix('.'+uuid4().hex+'.pending')
        from .business_payload import compact as pack
        pending.write_text(json.dumps(pack(result),ensure_ascii=False,allow_nan=False,separators=(',',':')),encoding='utf-8');os.replace(pending,path)
        for key,row in result['category_summary'].items():states[key].update(row)
        job.state='completed';job.progress=100;job.counts={**counts,'phase':'completed','cells_done':len(result['cells']),'cells_total':len(result['cells']),'categories_done':len(states)}
        job.result={'cells':len(result['cells']),'input_hash':result['input_hash'],'horizon_years':config['horizon_years']};job.updated_at=m.now()
