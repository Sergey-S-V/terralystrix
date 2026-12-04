"""Persistent, paced local-browser sweep: point first, all categories, then cells.

The localhost companion materializes one child at a time. No independent cron,
personal profile, unbounded retries or assertion of complete source coverage.
"""
import copy
import hashlib
import json
import math
import secrets
from datetime import datetime,timedelta

from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from pyproj import Transformer
from shapely.geometry import Point,box,mapping,shape
from shapely.ops import unary_union
from shapely import transform
from sqlalchemy import select,text
from sqlalchemy.orm.attributes import flag_modified

from . import models as m
from .browser_jobs import BrowserCategory,CATEGORIES,cooldown_until,folder
from .db import Session,transaction
from .geoanalysis import projected,radius_zone
from .yandex_browser import canonical_business_id

router=APIRouter(prefix='/api/browser/sweeps',tags=['Background browser sweep'])
STEP='browser_sweep'
TERMINAL={'completed','partial','failed','waiting_user','cancelled'}

class SweepInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    project_id:str
    request_key:str=Field(min_length=1,max_length=100)
    candidate_id:str|None=None
    priority_category:BrowserCategory='pickup_point'
    query_location:str|None=Field(default=None,min_length=1,max_length=100)
    radius_m:int=Field(default=500,ge=100,le=2000)
    cell_m:int=Field(default=1500,ge=500,le=5000)
    interval_seconds:int=Field(default=180,ge=120,le=3600)
    max_batches:int=Field(default=2000,ge=20,le=3000)

def build_plan(territory,crs,*,point=None,radius_m=500,cell_m=1500,categories=None):
    """Clip metric grid to a polygon, preserve holes and prioritize the point."""
    categories=list(categories or CATEGORIES)
    metric=projected(territory,crs)
    anchor=projected(Point(*point),crs) if point else metric.representative_point()
    priority=territory.intersection(radius_zone(*point,radius_m,crs)) if point else None
    if priority is not None and priority.is_empty:raise ValueError('Приоритетная точка вне рабочей зоны')
    remainder=territory.difference(priority) if priority is not None else territory
    rest=projected(remainder,crs)
    tasks=[]
    if priority is not None:
        tasks.extend({'kind':'search','category':category,'scope':mapping(priority),'order':[0,0,0,index]} for index,category in enumerate(categories))
    if rest.is_empty:return tasks
    west,south,east,north=rest.bounds
    nx,ny=math.ceil((east-west)/cell_m),math.ceil((north-south)/cell_m)
    if nx*ny>5000:raise ValueError('Слишком большая сетка: увеличьте размер участка')
    inverse=Transformer.from_crs(crs,4326,always_xy=True).transform
    cells=[]
    for x in range(nx):
        for y in range(ny):
            cell=box(west+x*cell_m,south+y*cell_m,west+(x+1)*cell_m,south+(y+1)*cell_m).intersection(rest)
            if cell.is_empty or cell.area<1:continue
            cells.append((cell.distance(anchor),x,y,cell))
    if len(cells)>400:raise ValueError('Больше 400 участков: увеличьте размер участка')
    for index,(_,x,y,cell) in enumerate(sorted(cells,key=lambda c:c[:3])):
        scope=mapping(transform(cell,inverse,interleaved=False).intersection(territory))
        tasks.extend({'kind':'search','category':category,'scope':scope,'order':[1,index,0,ci]} for ci,category in enumerate(categories))
    return tasks

def checkpoint(session,parent):
    cp=session.get(m.JobCheckpoint,(parent.id,STEP))
    if not cp:raise HTTPException(409,'План фонового сбора отсутствует')
    return cp

def store(cp,value):
    # Scheduler reads can flush before it materializes a child. Explicitly
    # persist subsequent nested queue mutations as well as the child ID.
    cp.value=copy.deepcopy(value)
    flag_modified(cp,'value')


def priority_queue(territory,crs,queue,point,categories,budget):
    """Preserve pending work and sort around a new point without losing cooldowns."""
    prefix=build_plan(territory,crs,point=point,radius_m=500,cell_m=5000,categories=categories)
    prefix=[t for t in prefix if t['order'][0]==0]
    identity=lambda t:json.dumps([t.get('kind'),t.get('category'),t.get('scope')],sort_keys=True)
    keys={identity(t) for t in queue};prefix=[t for t in prefix if identity(t) not in keys]
    if len(queue)+len(prefix)>budget:prefix=[]
    metric_point=projected(Point(*point),crs)
    ordered=sorted(enumerate(queue),key=lambda pair:(projected(shape(pair[1]['scope']),crs).distance(metric_point),pair[0]))
    rest=[{**t,'order':[1,index,1 if t['kind']=='detail' else 0,t['order'][3]]} for index,(_,t) in enumerate(ordered)]
    return [*prefix,*rest]


def reprioritise(project_id,candidate_id):
    if not candidate_id:return None
    with transaction() as session:
        session.execute(__import__('sqlalchemy').text('SELECT pg_advisory_xact_lock(hashtext(:key))'),{'key':'browser_sweep:'+project_id})
        p=session.get(m.Project,project_id);c=session.get(m.Candidate,candidate_id)
        parent=session.scalar(select(m.JobRun).where(m.JobRun.project_id==project_id,m.JobRun.kind==STEP,m.JobRun.state.in_(['running','waiting_browser','waiting_user'])).order_by(m.JobRun.created_at.desc()).with_for_update())
        if not p or not c or c.project_id!=project_id or not parent or c.properties.get('deleted_at'):return None
        if parent.config.get('candidate_id')==c.id and parent.config.get('candidate_revision')==c.revision:return describe(parent,checkpoint(session,parent))
        cp=checkpoint(session,parent);v=copy.deepcopy(cp.value)
        v['queue']=priority_queue(shape(p.territory_geojson),p.analysis_crs,v['queue'],(c.lon,c.lat),parent.config['categories'],max(0,parent.config['max_batches']-v.get('started',0)))
        parent.config={**parent.config,'candidate_id':c.id,'candidate_revision':c.revision}
        store(cp,v);parent.updated_at=m.now()
        return describe(parent,cp,cooldown_until(session,'local_chrome'))

def describe(parent,cp,deadline=None):
    v=cp.value
    return {'id':parent.id,'state':parent.state,'paused':v.get('paused',False),'reason':v.get('reason'),'categories':parent.config['categories'],
            'candidate_id':parent.config.get('candidate_id'),'batches_done':v['completed'],'searches_done':v.get('searches_done',0),
            'queued':len(v['queue']),'current_job_id':v.get('current_id'),'interval_seconds':parent.config['interval_seconds'],
            'next_at':v.get('not_before'),'cooldown_until':deadline,'max_batches':parent.config['max_batches'],
            'batches_started':v.get('started',0),'truncated':v.get('truncated',False),'world_completeness':'unknown'}

@router.post('')
def start(values:SweepInput):
    with transaction() as session:
        session.execute(text('SELECT pg_advisory_xact_lock(hashtext(:key))'),{'key':'browser_sweep:'+values.project_id})
        existing=session.scalar(select(m.JobRun).where(m.JobRun.request_key==values.request_key))
        if existing:
            if existing.kind!=STEP or existing.project_id!=values.project_id or existing.config.get('input')!=values.model_dump():raise HTTPException(409,'Ключ уже использован с другими параметрами')
            return describe(existing,checkpoint(session,existing))
        active=session.scalars(select(m.JobRun).where(m.JobRun.project_id==values.project_id,m.JobRun.kind==STEP,m.JobRun.state.in_(['running','waiting_browser','waiting_user']))).all()
        if active:raise HTTPException(409,'Для проекта уже есть фоновый план; продолжите или остановите его')
        p=session.get(m.Project,values.project_id)
        if not p or p.archived:raise HTTPException(404,'Проект не найден')
        point=None
        if values.candidate_id:
            c=session.get(m.Candidate,values.candidate_id)
            if not c or c.project_id!=p.id or (c.properties or {}).get('deleted_at'):raise HTTPException(404,'Локация проекта не найдена')
            point=(c.lon,c.lat)
        categories=[values.priority_category,*[c for c in CATEGORIES if c!=values.priority_category]]
        tasks=build_plan(shape(p.territory_geojson),p.analysis_crs,point=point,radius_m=values.radius_m,cell_m=values.cell_m,categories=categories)
        # Retained source observations are copied to a new project by coverage.
        # Reuse only successful, recent searches with their actual query scopes.
        from .source_quality import age_days
        datasets=session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.project_id==p.id,m.DatasetVersion.source_id=='yandex_browser',m.DatasetVersion.active.is_(True))).all()
        donors={p.id,*[d.manifest.get('cache_origin_project_id') for d in datasets]}-{None}
        cached={};reused=0
        if datasets:
            jobs=session.scalars(select(m.JobRun).where(m.JobRun.project_id.in_(donors),m.JobRun.kind=='browser_collect',m.JobRun.state=='completed').order_by(m.JobRun.created_at.desc()).limit(2000)).all()
            for job in jobs:
                age=age_days((job.result.get('manifest') or {}).get('observed_at') or job.updated_at.isoformat())
                if age is None or age>7 or not job.result.get('dataset_id') or job.config.get('org_record'):continue
                scope=job.config.get('query_scope')
                if scope:cached.setdefault(job.config.get('category'),[]).append(shape(scope))
            remaining=[]
            for task in tasks:
                if cached.get(task['category']) and unary_union(cached[task['category']]).covers(shape(task['scope'])):reused+=1
                else:remaining.append(task)
            tasks=remaining
        if len(tasks)>values.max_batches:raise HTTPException(422,'Число поисковых шагов превышает бюджет: увеличьте размер участка')
        config={**values.model_dump(),'input':values.model_dump(),'categories':categories,'city':p.city[:100],'scope':p.territory_geojson,'project_revision':p.revision,'execution':'local_chrome'}
        parent=m.JobRun(project_id=p.id,kind=STEP,state='waiting_browser' if tasks else 'completed',progress=0 if tasks else 100,config=config,request_key=values.request_key,fingerprint=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest(),result={'cached_searches':reused})
        session.add(parent);session.flush()
        cp=m.JobCheckpoint(job_id=parent.id,step=STEP,value={'queue':tasks,'completed':0,'started':0,'searches_done':0,'current_id':None,'seen_details':[],
                            'paused':False,'reason':None,'not_before':None,'truncated':False,'retried':[]})
        session.add(cp);session.flush()
        return describe(parent,cp)

@router.get('')
def status(project_id:str):
    with Session() as session:
        if not session.get(m.Project,project_id):raise HTTPException(404,'Проект не найден')
        p=session.scalar(select(m.JobRun).where(m.JobRun.project_id==project_id,m.JobRun.kind==STEP).order_by(m.JobRun.created_at.desc()))
        return {'sweep':describe(p,checkpoint(session,p),cooldown_until(session,'local_chrome')) if p else None,'categories':CATEGORIES}

class Action(BaseModel):
    action:str=Field(pattern='^(pause|resume|stop)$')

@router.post('/{parent_id}/control')
def control(parent_id:str,values:Action):
    with transaction() as session:
        p=session.scalar(select(m.JobRun).where(m.JobRun.id==parent_id).with_for_update())
        if not p or p.kind!=STEP:raise HTTPException(404,'Фоновый план не найден')
        if p.state in ('cancelled','completed','partial'):raise HTTPException(409,'План уже завершён')
        cp=checkpoint(session,p)
        _advance(session,p,cp)
        v=copy.deepcopy(cp.value)
        if values.action=='resume':
            project=session.get(m.Project,p.project_id)
            if project.revision!=p.config['project_revision']:raise HTTPException(409,'Контур изменён: создайте новый план')
            v['paused']=False;v['reason']=None;p.state='waiting_browser'
        else:
            v['paused']=True;v['reason']='Пауза пользователя' if values.action=='pause' else 'Остановлено пользователем'
            p.state='waiting_user' if values.action=='pause' else 'cancelled'
            if values.action=='stop':p.cancel_requested=True
            child=session.get(m.JobRun,v['current_id']) if v.get('current_id') else None
            if child and child.state not in TERMINAL:
                child.cancel_requested=True
                v['requeue_cancelled']=True
                if child.state=='waiting_browser':child.state='cancelled'
        store(cp,v);p.updated_at=m.now()
        return describe(p,cp,cooldown_until(session,'local_chrome'))

def _advance(session,p,cp):
    v=copy.deepcopy(cp.value)
    child=session.get(m.JobRun,v['current_id']) if v.get('current_id') else None
    if child and child.state in TERMINAL:
        task=v.pop('current_task');v['current_id']=None
        status=(child.result or {}).get('manifest',{}).get('http_status')
        if child.state in ('waiting_user','failed','cancelled'):
            kind=(child.last_error or {}).get('kind')
            if status==429 or kind=='local_browser_disconnected':
                attempt=min(10,task.get('rate_retry',0)+1);task['rate_retry']=attempt
                v['queue'].insert(0,task)
                seconds=min(21600,1800*2**min(4,attempt-1)) if status==429 else min(3600,60*2**min(6,attempt-1))
                deadline=m.now()+timedelta(seconds=seconds)
                source_deadline=cooldown_until(session,'local_chrome') if status==429 else None
                if source_deadline:deadline=max(deadline,datetime.fromisoformat(source_deadline))
                v['not_before']=deadline.isoformat();p.state='waiting_browser'
                v['reason']='HTTP 429: автоматический повтор после паузы источника' if status==429 else 'Помощник отключился: сохранённый шаг будет повторён автоматически после подключения'
            elif child.state=='cancelled' and v.pop('requeue_cancelled',False):
                v['queue'].insert(0,task)
            else:
                v['queue'].insert(0,task);v['paused']=True;p.state='waiting_user'
                v['reason']='Источник требует проверки доступа. Остальные источники собираются независимо; автоматического обхода проверки нет.'
        else:
            v['completed']+=1
            if task['kind']=='search':
                v['searches_done']+=1
                path=folder(p.project_id)/(child.id+'.json')
                payload=json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
                for row in payload.get('records',[]):
                    ident=canonical_business_id(row.get('source_url'))
                    if not ident or ident!=row.get('business_id') or ident in v['seen_details'] or ident in child.config.get('skip_detail_ids',[]) or row.get('lon') is not None:continue
                    v['seen_details'].append(ident)
                    if v['completed']+len(v['queue'])>=p.config['max_batches']:
                        v['truncated']=True;continue
                    v['queue'].append({'kind':'detail','category':task['category'],'scope':task['scope'],'org_record':row,
                                       'order':[task['order'][0],task['order'][1],1,task['order'][3]]})
            v['not_before']=(m.now()+timedelta(seconds=p.config['interval_seconds'])).isoformat()
            v['reason']=None
        v['queue'].sort(key=lambda t:t['order'])
        p.progress=min(99,int(v['completed']*100/max(1,v['completed']+len(v['queue']))))
        p.counts={'batches_done':v['completed'],'searches_done':v['searches_done'],'queued':len(v['queue'])};p.updated_at=m.now()
    store(cp,v)
    return v

def schedule_next(session,project_id=None):
    """Called under the global local-browser claim lock; emits at most one child."""
    query=select(m.JobRun).where(m.JobRun.kind==STEP,m.JobRun.state.in_(['waiting_browser','running','waiting_user']))
    if project_id:query=query.where(m.JobRun.project_id==project_id)
    parents=session.scalars(query.order_by(m.JobRun.created_at).with_for_update()).all()
    emitted=False
    for p in parents:
        cp=checkpoint(session,p);v=_advance(session,p,cp)
        project=session.get(m.Project,p.project_id)
        if p.cancel_requested or project.revision!=p.config['project_revision']:
            p.state='cancelled' if p.cancel_requested else 'failed';v['paused']=True;v['reason']='План остановлен: контур изменён или запрошена отмена'
            child=session.get(m.JobRun,v['current_id']) if v.get('current_id') else None
            if child and child.state not in TERMINAL:child.cancel_requested=True
            store(cp,v);continue
        if v['paused'] or v.get('current_id'):continue
        if not v['queue']:
            p.state='partial' if v['truncated'] else 'completed';p.progress=100
            p.result={'batches_done':v['completed'],'world_completeness':'unknown','truncated':v['truncated']};continue
        if v.get('started',0)>=p.config['max_batches']:
            p.state='partial';v['truncated']=True;v['reason']='Достигнут предельный бюджет заданий';store(cp,v)
            p.result={'batches_done':v['completed'],'remaining':len(v['queue']),'world_completeness':'unknown'};continue
        if v.get('not_before') and datetime.fromisoformat(v['not_before'])>m.now():continue
        if emitted or cooldown_until(session,'local_chrome'):continue
        # Manual work and other plans share one source/browser slot.
        occupied=session.scalars(select(m.JobRun).where(m.JobRun.kind=='browser_collect',m.JobRun.state.in_(['waiting_browser','running','finalizing']))).all()
        if any(j.config.get('execution')=='local_chrome' for j in occupied):continue
        task=v['queue'].pop(0)
        ident=secrets.token_hex(8)
        config={'project_id':p.project_id,'request_key':f'sweep:{p.id}:{ident}','category':task['category'],'execution':'local_chrome',
                'city':p.config['city'],'scope':p.config['scope'],'query_scope':task['scope'],'bbox':list(shape(task['scope']).bounds),
                'project_revision':p.config['project_revision'],'max_cards':1 if task['kind']=='detail' else 10,
                'query_location':p.config.get('query_location') if task['order'][0]==0 else None,'sweep_id':p.id,'minimize_window':True,
                'budget':{'cards':1 if task['kind']=='detail' else 10,'seconds':180,'pages':2,'requests':200}}
        if task['kind']=='detail':config['org_record']=task['org_record']
        versions=session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.project_id==p.project_id,m.DatasetVersion.source_id=='yandex_browser',m.DatasetVersion.active.is_(True))).all()
        config['skip_detail_ids']=[o.external_id for d in versions for o in session.scalars(select(m.SourceObservation).where(m.SourceObservation.dataset_id==d.id))]
        child=m.JobRun(project_id=p.project_id,kind='browser_collect',state='waiting_browser',config=config,request_key=config['request_key'],fingerprint=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest())
        session.add(child);session.flush()
        v['started']=v.get('started',0)+1
        v['current_id']=child.id;v['current_task']=task;store(cp,v);p.state='running';p.updated_at=m.now();emitted=True

def cancel_children(session,parent):
    cp=checkpoint(session,parent);v=copy.deepcopy(cp.value)
    v['paused']=True;v['reason']='Остановлено пользователем';store(cp,v)
    child=session.get(m.JobRun,v['current_id']) if v.get('current_id') else None
    if child and child.state not in TERMINAL:
        child.cancel_requested=True
        if child.state=='waiting_browser':child.state='cancelled'
    parent.state='cancelled'
