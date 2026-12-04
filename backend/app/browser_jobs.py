"""Project-scoped, serial ordinary browser collection, without a paid Maps API."""
import csv,io,json,math,os,re
import secrets
from datetime import datetime,timedelta,timezone
from uuid import uuid4
from fastapi import APIRouter,HTTPException
from fastapi.responses import Response
from pydantic import BaseModel,ConfigDict,Field
from typing import Literal
from sqlalchemy import select
from geoalchemy2.shape import from_shape,to_shape
from shapely.geometry import Point,shape,mapping
from shapely.ops import unary_union
from .config import settings
from .db import Session,transaction
from . import models as m
from .geoanalysis import radius_zone,multi
from .jobs import enqueue
from .imports import safe_csv

SOURCE='yandex_browser'
from .categories import Category, LABELS
CATEGORIES=LABELS
BrowserCategory=Category
router=APIRouter(prefix='/api/browser',tags=['Public browser collection'])

def cooldown_until(session,execution):
    """Respect source Retry-After across projects, not only the current button."""
    recent=session.scalars(select(m.JobRun).where(m.JobRun.kind=='browser_collect',m.JobRun.state.in_(['waiting_user','failed'])).order_by(m.JobRun.updated_at.desc()).limit(100)).all()
    deadlines=[]
    for job in recent:
        manifest=(job.result or {}).get('manifest',{})
        if job.config.get('execution','server')==execution and manifest.get('http_status')==429:
            pause=manifest.get('retry_after_seconds')
            seconds=pause if isinstance(pause,int) and pause>=0 else 1800
            deadline=job.updated_at+timedelta(seconds=min(31536000,seconds))
            if deadline>m.now():deadlines.append(deadline)
    return max(deadlines).isoformat() if deadlines else None
class CollectInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    project_id:str;request_key:str=Field(min_length=1,max_length=200)
    category:BrowserCategory='pickup_point'
    candidate_id:str|None=None;radius_m:int=Field(default=500,ge=100,le=2000)
    max_cards:int=Field(default=20,ge=1,le=50)
    execution:Literal['server','local_chrome']='server'
    query_location:str|None=Field(default=None,min_length=1,max_length=100)

@router.post('/collect')
def collect(values:CollectInput):
    with Session() as session:
        deadline=cooldown_until(session,values.execution)
        if deadline and not session.scalar(select(m.JobRun.id).where(m.JobRun.request_key==values.request_key)):
            raise HTTPException(429,'Источник попросил паузу. Следующая попытка после '+deadline)
        p=session.get(m.Project,values.project_id)
        if not p:raise HTTPException(404,'Проект не найден')
        scope=shape(p.territory_geojson)
        if values.candidate_id:
            c=session.get(m.Candidate,values.candidate_id)
            if not c or c.project_id!=p.id:raise HTTPException(404,'Локация этого проекта не найдена')
            scope=scope.intersection(radius_zone(c.lon,c.lat,values.radius_m,p.analysis_crs))
        if scope.is_empty:raise ValueError('Зона сбора пуста')
        config={**values.model_dump(),'source':SOURCE,'city':p.city[:100],'scope':mapping(scope),'bbox':list(scope.bounds),'project_revision':p.revision,'budget':{'cards':values.max_cards,'seconds':180,'pages':2,'requests':200}}
    job=enqueue('browser_collect',config,values.project_id,dispatch=values.execution=='server')
    return {'id':job.id,'state':job.state,'kind':job.kind,'budget':config['budget']}

def project(pid):
    with Session() as session:
        p=session.get(m.Project,pid)
        if not p:raise HTTPException(404,'Проект не найден')
        return p

def folder(pid):return settings.data_dir/'prepared'/'browser'/project(pid).id

def normalize_records(records,scope):
    """Only independent provider org coordinates enter the spatial catalogue."""
    accepted=[];seen=set();unlocated=outside=invalid=0
    for row in records:
        ident=str(row.get('business_id') or '');url=row.get('source_url') or ''
        from .yandex_browser import canonical_business_id
        canonical=url.split('?')[0].split('#')[0]
        if canonical_business_id(url)!=ident or not ident.isdigit() or not row.get('name'):
            invalid+=1;continue
        if ident in seen:continue
        seen.add(ident)
        try:x,y=float(row['lon']),float(row['lat'])
        except (KeyError,TypeError,ValueError):unlocated+=1;continue
        if not math.isfinite(x) or not math.isfinite(y) or not -180<=x<=180 or not -90<=y<=90:
            invalid+=1;continue
        if row.get('coordinate_source')=='public UI route destination':
            from .yandex_browser import route_destination
            if route_destination(row.get('coordinate_evidence_url'),ident)!=(x,y):
                invalid+=1;continue
        elif row.get('coordinate_source')!='schema.org Organization.geo':
            unlocated+=1;continue
        if not scope.covers(Point(x,y)):outside+=1;continue
        label=str(row.get('category') or '').casefold()
        tags={};broad=['services']
        if re.search(r'пункт\w*\s+выдач',label):tags={'shop':'outpost'};broad=['retail']
        elif 'аптек' in label:tags={'amenity':'pharmacy'};broad=['health']
        elif 'продукт' in label or 'супермаркет' in label:tags={'shop':'supermarket' if 'супермаркет' in label else 'convenience'};broad=['retail']
        elif 'кофейн' in label or 'кафе' in label:tags={'amenity':'cafe'};broad=['food']
        elif 'ресторан' in label:tags={'amenity':'restaurant'};broad=['food']
        elif 'стоматолог' in label:tags={'amenity':'dentist'};broad=['health']
        elif 'больниц' in label:tags={'amenity':'hospital'};broad=['health']
        elif re.search(r'поликлиник|клиника',label):tags={'amenity':'clinic'};broad=['health']
        elif 'медицинск' in label:broad=['health']
        elif 'детский сад' in label:tags={'amenity':'kindergarten'};broad=['education']
        elif 'школ' in label:tags={'amenity':'school'};broad=['education']
        elif 'университет' in label:tags={'amenity':'university'};broad=['education']
        elif re.search(r'образован|учебн',label):broad=['education']
        elif re.search(r'бизнес.центр|офис',label):tags={'office':'yes'};broad=['office']
        elif re.search(r'транспорт|автовокзал|железнодорожн',label):broad=['transport']
        elif 'магазин' in label:tags={'shop':'yes'};broad=['retail']
        # Public type Store does not establish a grocery/PVZ category by itself.
        accepted.append({'external_id':ident,'name':str(row['name'])[:300],'address':row.get('address'),'lon':x,'lat':y,'categories':broad,'categories_raw':tags,'provider_category':row.get('category'),'source_url':canonical,'observed_at':row.get('observed_at'),'source_updated_at':None,'status_raw':'unknown','coordinate_precision':'provider organization point; entrance not verified','coordinate_source':row['coordinate_source'],'coordinate_evidence_url':row.get('coordinate_evidence_url'),'schema_version':'public-yandex-dom/2','adapter_version':'ordinary-browser/2'})
        for field in ('phone','website','opening_hours','description'):
            value=row.get(field)
            if field=='website':
                from .yandex_browser import public_website
                value=public_website(value)
            if isinstance(value,str) and value.strip():accepted[-1][field]=value.strip()[:2000]
    return accepted,{'mapped':len(accepted),'unlocated':unlocated,'outside_scope':outside,'invalid':invalid}

def merge_records(previous,current,territory):
    """A partial page never establishes closures or deletes previous observations."""
    merged={r['external_id']:r for r in previous if territory.covers(Point(r['lon'],r['lat']))}
    merged.update({r['external_id']:r for r in current})
    if len(merged)>10000:raise ValueError('Каталог браузера превысил 10000 записей; прежняя версия сохранена')
    return list(merged.values())

def snapshot(pid,jobid,payload):
    target=folder(pid)/(jobid+'.json');target.parent.mkdir(parents=True,exist_ok=True)
    with transaction() as session:
        session.execute(__import__('sqlalchemy').text('SELECT pg_advisory_xact_lock(1001)'))
        temp=target.with_suffix('.'+uuid4().hex+'.pending');temp.write_text(json.dumps(payload,ensure_ascii=False,allow_nan=False),encoding='utf-8');os.replace(temp,target)
    return target

def publish(job_id,records,manifest):
    with transaction() as session:
        job=session.get(m.JobRun,job_id);p=session.get(m.Project,job.project_id)
        session.execute(__import__('sqlalchemy').text('SELECT pg_advisory_xact_lock(hashtext(:key))'),{'key':'browser_catalogue:'+p.id})
        from .entity_resolution import lock_project,reconcile_project
        lock_project(session,p.id)
        if job.cancel_requested:return None
        existing=session.scalar(select(m.DatasetVersion).where(m.DatasetVersion.project_id==p.id,m.DatasetVersion.source_id==SOURCE,m.DatasetVersion.manifest['browser_job_id'].astext==job_id))
        if existing:return existing.id
        if job.config['project_revision']!=p.revision:raise ValueError('Контур изменился во время сбора. Результат сохранён отдельно; каталог не заменён.')
        previous=session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.project_id==p.id,m.DatasetVersion.source_id==SOURCE,m.DatasetVersion.active.is_(True))).all()
        old=[]
        for d in previous:old.extend(o.fields for o in session.scalars(select(m.SourceObservation).where(m.SourceObservation.dataset_id==d.id)))
        combined=merge_records(old,records,shape(p.territory_geojson))
        if not combined:return None
        source=session.get(m.Source,SOURCE)
        if source is None:
            source=m.Source(id=SOURCE,name='Яндекс Карты · публичные карточки',passport={'method':'Ordinary browser; public rendered DOM/schema.org; no paid API key','terms_url':'https://yandex.ru/legal/maps_termsofuse/','attribution':'Яндекс Карты','world_completeness':'unknown','retention':'Local browser snapshots; no redistribution rights inferred'})
            session.add(source);session.flush()
        queried=unary_union([shape(job.config.get('query_scope',job.config['scope'])),*(to_shape(d.coverage) for d in previous)]).intersection(shape(p.territory_geojson))
        actual_categories=sorted({category for r in combined for category in r['categories']})
        requested_categories=sorted({job.config['category'],*(category for d in previous for category in d.manifest.get('requested_categories',[]))})
        dataset=m.DatasetVersion(project_id=p.id,source_id=SOURCE,status='published',active=True,coverage=from_shape(multi(queried),srid=4326),manifest={**manifest,'browser_job_id':job_id,'records':len(combined),'new_mapped':len(records),'completion':'partial_incremental','retained_previous_records':len(combined)-len(records),'world_completeness':'unknown','categories':actual_categories,'requested_categories':requested_categories,'adapter_version':'ordinary-browser/2','query_scope':job.config['scope'],'note':'Incremental observations; coverage describes queried scopes, not completeness. No closures inferred. Multiple sources must not be assumed independent.'})
        session.add(dataset);session.flush()
        for fields in combined:
            key=f'{SOURCE}:{p.id}:{fields["external_id"]}'
            place=session.scalar(select(m.CanonicalPlace).where(m.CanonicalPlace.source_key==key))
            point=from_shape(Point(fields['lon'],fields['lat']),srid=4326)
            if place is None:
                place=m.CanonicalPlace(project_id=p.id,source_key=key,name=fields['name'],categories=fields['categories'],fields=fields,point=point,overrides={});session.add(place)
            else:
                effective={**fields,**place.overrides};place.fields=fields;place.name=effective['name'];place.categories=effective['categories'];place.point=from_shape(Point(effective['lon'],effective['lat']),srid=4326)
            session.flush()
            obs=m.SourceObservation(dataset_id=dataset.id,source_id=SOURCE,external_id=fields['external_id'],fields=fields,payload_hash=__import__('hashlib').sha256(json.dumps(fields,sort_keys=True).encode()).hexdigest(),point=point);session.add(obs);session.flush()
            alias=session.scalar(select(m.PlaceMerge).where(m.PlaceMerge.secondary_id==place.id,m.PlaceMerge.active.is_(True)))
            target=alias.primary_id if alias else place.id
            session.add(m.PlaceLink(place_id=target,observation_id=obs.id,dataset_id=dataset.id))
            session.add(m.FieldChoice(place_id=target,observation_id=obs.id,fields={'source':'public_browser'},rule='browser_source' if not alias else 'confirmed_merge_secondary'))
        for d in previous:d.active=False
        session.flush()
        identity=reconcile_project(session,p.id)
        dataset.manifest={**dataset.manifest,'canonical_identity':identity}
        target=settings.data_dir/'published'/(dataset.id+'.manifest.json');target.parent.mkdir(parents=True,exist_ok=True)
        temporary=target.with_suffix('.'+uuid4().hex+'.pending');temporary.write_text(json.dumps(dataset.manifest,ensure_ascii=False,allow_nan=False),encoding='utf-8');os.replace(temporary,target)
        return dataset.id

def run(job_id):
    from .yandex_browser import collect as collect_browser
    from .datasets import checkpoint
    with Session() as session:config=dict(session.get(m.JobRun,job_id).config)
    def cancelled():
        with Session() as session:return session.get(m.JobRun,job_id).cancel_requested
    def progress(value):
        with transaction() as session:
            job=session.get(m.JobRun,job_id);job.counts={**job.counts,**value};job.progress=min(85,10+value.get('records',0)*70//config['max_cards']);job.updated_at=m.now();checkpoint(session,job_id,'browser_progress',value)
    payload=collect_browser(config.get('query_location') or config['city'],config['bbox'],CATEGORIES[config['category']],max_cards=config['max_cards'],max_seconds=180,checkpoint_callback=progress,cancel_callback=cancelled)
    finish(job_id,payload)

def finish(job_id,payload):
    with Session() as session:config=dict(session.get(m.JobRun,job_id).config)
    rows,counts=normalize_records(payload['records'],shape(config['scope']))
    snapshot(config['project_id'],job_id,{**payload,'scope':config['scope'],'counts':counts,'mapped_records':rows})
    dataset_id=None
    if rows and payload['status'] in ('public','partial'):dataset_id=publish(job_id,rows,payload['manifest'])
    with transaction() as session:
        job=session.get(m.JobRun,job_id);status=payload['status']
        job.state='cancelled' if job.cancel_requested or status=='cancelled' else 'waiting_user' if status=='access_required' else 'partial' if status in ('public','partial','empty','resource_limit') else 'failed'
        job.progress=100;job.updated_at=m.now();job.counts={**job.counts,**counts}
        job.result={'source':SOURCE,'observed_at':payload['manifest']['observed_at'],'found':len(payload['records']),**counts,'dataset_id':dataset_id,'manifest':payload['manifest'],'snapshot_job_id':job_id}
        if status not in ('public','partial'):
            job.last_error={'kind':status,'message':'Яндекс ограничил доступ (HTTP 403/429 или проверка). Автоматический сбор остановлен; прежние данные сохранены.' if status=='access_required' else 'Публичные карточки не получены. Прежние данные сохранены; подробности в результате задания.'}

@router.get('/status')
def status(project_id:str):
    project(project_id)
    with Session() as session:
        jobs=session.scalars(select(m.JobRun).where(m.JobRun.project_id==project_id,m.JobRun.kind=='browser_collect').order_by(m.JobRun.created_at.desc()).limit(5)).all()
        active=session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.project_id==project_id,m.DatasetVersion.source_id==SOURCE,m.DatasetVersion.active.is_(True))).all()
        helper=session.get(m.AppSetting,'local_browser_helper')
        seen=helper.value if helper else {}
        recent=bool(seen.get('last_seen') and (m.now()-datetime.fromisoformat(seen['last_seen'])).total_seconds()<90)
        helper_status={'online':recent and seen.get('project_id') in (None,project_id),'last_seen':seen.get('last_seen'),'job_id':seen.get('job_id') if recent else None,'scope':'all_projects' if seen.get('project_id') is None else 'one_project'}
        return {'jobs':[{'id':j.id,'state':j.state,'progress':j.progress,'result':j.result,'last_error':j.last_error,'category':j.config['category']} for j in jobs],'mapped_catalogue_records':sum(d.manifest.get('records',0) for d in active),'source_id':SOURCE,'helper':helper_status}

@router.get('/snapshots/{job_id}/export')
def export(job_id:str,project_id:str):
    if not re.fullmatch(r'[0-9a-f-]{36}',job_id):raise HTTPException(404,'Снимок не найден')
    path=folder(project_id)/(job_id+'.json')
    if not path.is_file():raise HTTPException(404,'Снимок этого проекта не найден')
    payload=json.loads(path.read_text(encoding='utf-8'));output=io.StringIO();cols=['business_id','name','address','category','lon','lat','coordinate_source','observed_at','source_url'];w=csv.writer(output);w.writerow(cols)
    for row in payload['records']:w.writerow([safe_csv(row.get(k,'')) for k in cols])
    return Response(output.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="browser-organizations.csv"'})


class ClaimInput(BaseModel):
    project_id:str|None=None
    worker_id:str|None=Field(default=None,min_length=1,max_length=100)

def helper_seen(session,values,job_id=None):
    item=session.get(m.AppSetting,'local_browser_helper')
    value={'last_seen':m.now().isoformat(),'project_id':values.project_id,'worker_id':values.worker_id,'job_id':job_id}
    if item:item.value=value
    else:session.add(m.AppSetting(key='local_browser_helper',value=value))

class HeartbeatInput(ClaimInput):
    job_id:str|None=None
    token:str|None=Field(default=None,max_length=200)

@router.post('/local/heartbeat')
def heartbeat(values:HeartbeatInput):
    with transaction() as session:
        session.execute(__import__('sqlalchemy').text("SELECT pg_advisory_xact_lock(hashtext('browser_local_claim'))"))
        if values.job_id:
            job=session.scalar(select(m.JobRun).where(m.JobRun.id==values.job_id).with_for_update())
            cp=session.get(m.JobCheckpoint,(values.job_id,'local_browser'))
            if not job or not cp or not values.token or not secrets.compare_digest(values.token,cp.value.get('token','')):raise HTTPException(404,'Локальное задание не найдено')
            if job.state in ('running','finalizing'):job.updated_at=m.now()
            cancelled=job.cancel_requested
        else:cancelled=False
        helper_seen(session,values,values.job_id)
        return {'online':True,'cancel_requested':cancelled}

@router.post('/local/claim')
def claim(values:ClaimInput):
    """A local helper claims one UI-requested job; nothing is sent to Docker's browser."""
    with transaction() as session:
        from .database_reset import maintenance
        if maintenance(session):return {'job':None,'maintenance':True}
        session.execute(__import__('sqlalchemy').text("SELECT pg_advisory_xact_lock(hashtext('browser_local_claim'))"))
        helper_seen(session,values)
        from .browser_sweeps import schedule_next
        schedule_next(session,values.project_id)
        deadline=cooldown_until(session,'local_chrome')
        if deadline:return {'job':None,'cooldown_until':deadline}
        # The sweep defers transport failures and keeps the saved task; an
        # access challenge is a separate state and cannot be bypassed.
        running=session.scalars(select(m.JobRun).where(m.JobRun.kind=='browser_collect',m.JobRun.state=='running',m.JobRun.updated_at<m.now()-timedelta(minutes=5)).with_for_update()).all()
        for old in running:
            if old.config.get('execution')=='local_chrome':
                old.state='cancelled' if old.cancel_requested else 'failed';old.updated_at=m.now()
                old.last_error={'kind':'local_browser_disconnected','message':'Локальный сборщик не отвечает. Шаг фонового плана сохранён и повторится после подключения; прежний каталог сохранён.'}
        occupied=session.scalars(select(m.JobRun).where(m.JobRun.kind=='browser_collect',m.JobRun.state.in_(['running','finalizing']))).all()
        for occupied_job in occupied:
            if occupied_job.config.get('execution')!='local_chrome':continue
            cp=session.get(m.JobCheckpoint,(occupied_job.id,'local_browser'))
            if values.worker_id and cp and cp.value.get('worker_id')==values.worker_id and cp.value.get('phase')=='claimed':
                return {'job':{'id':occupied_job.id,'config':occupied_job.config},'token':cp.value['token']}
            return {'job':None}
        query=select(m.JobRun).where(m.JobRun.kind=='browser_collect',m.JobRun.state=='waiting_browser',m.JobRun.cancel_requested.is_(False)).order_by(m.JobRun.created_at).with_for_update(skip_locked=True)
        if values.project_id:query=query.where(m.JobRun.project_id==values.project_id)
        job=next((j for j in session.scalars(query) if j.config.get('execution')=='local_chrome'),None)
        if not job:return {'job':None}
        token=secrets.token_urlsafe(32)
        cp=session.get(m.JobCheckpoint,(job.id,'local_browser'))
        if cp:cp.value={'token':token,'phase':'claimed','worker_id':values.worker_id}
        else:session.add(m.JobCheckpoint(job_id=job.id,step='local_browser',value={'token':token,'phase':'claimed','worker_id':values.worker_id}))
        job.state='running';job.progress=5;job.updated_at=m.now()
        return {'job':{'id':job.id,'config':job.config},'token':token}

class LocalRecord(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    business_id:str=Field(pattern=r'^\d{1,20}$')
    name:str=Field(min_length=1,max_length=500)
    address:str|None=Field(default=None,max_length=500)
    category:str|None=Field(default=None,max_length=500)
    source_url:str=Field(max_length=3000)
    observed_at:datetime
    lon:float|None=None;lat:float|None=None
    coordinate_source:Literal['schema.org Organization.geo','public UI route destination']|None=None
    coordinate_evidence_url:str|None=Field(default=None,max_length=3000)
    phone:str|None=Field(default=None,max_length=200)
    website:str|None=Field(default=None,max_length=2000)
    opening_hours:str|None=Field(default=None,max_length=1000)
    description:str|None=Field(default=None,max_length=2000)

class LocalResult(BaseModel):
    model_config=ConfigDict(extra='forbid')
    token:str=Field(min_length=20,max_length=100)
    status:Literal['public','partial','empty','resource_limit','transient_network','unavailable','access_required','cancelled']
    records:list[LocalRecord]=Field(max_length=50)
    http_status:int|None=Field(default=None,ge=100,le=599)
    observed_at:datetime
    requests:int|None=Field(default=None,ge=0,le=200)
    seconds:float=Field(ge=0,le=185,allow_inf_nan=False)
    retry_after_seconds:int|None=Field(default=None,ge=0,le=31536000)

@router.post('/local/{job_id}/result')
def local_result(job_id:str,values:LocalResult):
    # Serialize identical deliveries while allowing recovery after API restart.
    # This lock-only session must not hold the backup barrier: finish() takes
    # that barrier exclusively while saving its file snapshot.
    with Session() as serial:
        with serial.begin():
            serial.execute(__import__('sqlalchemy').text('SELECT pg_advisory_xact_lock(hashtext(:key))'),{'key':'browser_receipt:'+job_id})
            return _local_result(job_id,values)

def _local_result(job_id,values):
    receipt_hash=__import__('hashlib').sha256(json.dumps(values.model_dump(mode='json'),sort_keys=True).encode()).hexdigest()
    with transaction() as session:
        job=session.scalar(select(m.JobRun).where(m.JobRun.id==job_id).with_for_update())
        cp=session.get(m.JobCheckpoint,(job_id,'local_browser'))
        if not job or job.kind!='browser_collect' or job.config.get('execution')!='local_chrome' or not cp or not secrets.compare_digest(values.token,cp.value['token']):
            raise HTTPException(404,'Локальное задание не найдено')
        if job.cancel_requested:
            job.state='cancelled';job.updated_at=m.now()
            return {'id':job.id,'state':'cancelled','result':job.result}
        if cp.value.get('phase')=='finished':return {'id':job.id,'state':job.state,'result':job.result}
        recovering=cp.value.get('phase')=='received' and cp.value.get('receipt_hash')==receipt_hash
        if not recovering and (job.state not in ('running','cancelled') or cp.value.get('phase')!='claimed'):raise HTTPException(409,'Результат уже обрабатывается или задание остановлено')
        if len(values.records)>job.config['max_cards']:raise HTTPException(422,'Число карточек превышает бюджет задания')
        config=dict(job.config);job.state='finalizing';job.updated_at=m.now();cp.value={**cp.value,'phase':'received','receipt_hash':receipt_hash}
    from .yandex_browser import build_search_url
    manifest={'source':'yandex_maps_public_browser','source_url':build_search_url(config.get('query_location') or config['city'],config['bbox'],CATEGORIES[config['category']]),'status':values.status,'http_status':values.http_status,'observed_at':values.observed_at.isoformat(),'network':{'requests':values.requests,'seconds':values.seconds},'browser_mode':{'headed':True,'persistent_profile':True,'channel':'chrome','pause_seconds':7},'retry_after_seconds':values.retry_after_seconds,'world_complete':False,'coverage':'bounded search; citywide coverage unknown','extraction':'public visible DOM/schema.org or public UI route tied to org ID'}
    if config.get('org_record'):manifest['source_url']=config['org_record']['source_url']
    if config.get('sweep_id'):manifest['sweep_id']=config['sweep_id'];manifest['query_scope']=config['query_scope']
    payload={'records':[r.model_dump(mode='json') for r in values.records],'status':values.status,'manifest':manifest}
    try:finish(job_id,payload)
    except Exception:
        with transaction() as session:
            job=session.get(m.JobRun,job_id);job.state='cancelled' if job.cancel_requested else 'failed';job.updated_at=m.now()
            job.last_error={'kind':'local_publication_failed','message':'Результат сохранён отдельно; публикация не выполнена. Проверьте контур проекта и диагностику API.'}
        raise
    with transaction() as session:
        job=session.get(m.JobRun,job_id);cp=session.get(m.JobCheckpoint,(job_id,'local_browser'));cp.value={**cp.value,'phase':'finished'}
        from .notifications import job_event
        if not job.config.get('sweep_id'):job_event(session,job)
        return {'id':job.id,'state':job.state,'result':job.result}
