"""Persistent server-side preparation, independent jobs and durable dispatch recovery.

Execution completion and usable evidence are deliberately different properties.
No worker waits on another job in its own queue.
"""
import hashlib
import json
import logging
from datetime import timedelta
from sqlalchemy import select,text
from . import models as m
from .db import Session,transaction

VERSION='project-preparation/1'
ACTIVE={'queued','running','waiting_retry','waiting_browser','finalizing'}
CATALOGUES=('catalogue','network_catalogue','alternative_atp','alternative_overture')
# Hours, execution channel, priority, dependencies. Channels prevent source bursts.
LAYERS={
 'browser':(24,'browser-plan',110,()),
 'catalogue':(24,'public-osm',100,()),
 'population':(24*7,'population-download',100,()),
 'network_catalogue':(24,'vkusvill-public',85,()),
 'alternative_atp':(24,'atp-public',85,()),
 'alternative_overture':(24,'overture-public',85,()),
 'properties':(6,'property-city',80,()),
 'demography':(24,'official-statistics',80,()),
 'labour':(24,'trudvsem-public',80,()),
 'local_environment':(24*7,'public-osm',75,()),
 'construction':(24,'public-osm',75,()),
 'network_conditions':(24,'network-conditions',70,()),
 'routing':(24*7,'public-osm',70,()),
 'transit':(24,'gtfs-public',65,()),
 'measured_footfall':(24,'footfall-registry',60,()),
 'economic_parameters':(1,'price-discovery',55,CATALOGUES),
 'location_analysis':(1,'analysis-cpu',45,('population',*CATALOGUES)),
 'business_map':(1,'analysis-cpu',40,('population','economic_parameters',*CATALOGUES)),
}


def phase_scope(layer,project,candidate=None):
    value={'version':VERSION,'project_revision':project.revision}
    if layer in ('browser','location_analysis'):
        value.update(candidate_id=candidate.id if candidate else None,candidate_revision=candidate.revision if candidate else None)
    return value


def dependencies_ready(layer,jobs):
    dependencies=LAYERS[layer][3]
    if not dependencies:return True
    # At least one real catalogue is enough to start partial results; if all
    # providers failed, compute an explicit NoData result instead of waiting forever.
    required=[key for key in dependencies if key not in CATALOGUES]
    if any(key not in jobs or jobs[key].state in ACTIVE|{'waiting_dependency'} for key in required):return False
    if any(key in CATALOGUES for key in dependencies):
        available=any((jobs.get(key).result or {}).get('data_available') for key in CATALOGUES if jobs.get(key))
        ended=all(key in jobs and jobs[key].state not in ACTIVE|{'waiting_dependency'} for key in CATALOGUES)
        return available or ended
    return True


def due(layer,job,scope,at):
    if not job or job.config.get('scope')!=scope:return True
    if job.state in ACTIVE|{'waiting_dependency'}:return False
    if job.state=='cancelled':return False
    result=job.result or {}
    if job.state=='completed' and layer=='population' and result.get('dataset_id'):
        if result.get('valid_coverage_fraction') is None:return True
        from .population import load_dataset
        try:load_dataset(result['dataset_id'])
        except (ValueError,OSError,KeyError):return True
    hours=LAYERS[layer][0]
    if job.state in ('partial','failed'):
        hours=6 if result.get('status') in ('unsupported_scope','no_public_provider') else min(6,1/12*2**min(6,job.config.get('retry_streak',0)))
    if job.state=='completed' and layer=='business_map':
        # Other inputs may finish later than the first provisional map.
        from .business_routes import project,signature,read
        cached=read(job.project_id,0,expanded=False)
        if not cached or cached.get('signature')!=signature(project(job.project_id)):return True
    if job.state=='completed' and layer=='location_analysis' and (result.get('result') or {}).get('analysis_id'):
        from .main import analysis_dict
        with Session() as session:
            analysis=session.get(m.AnalysisRun,result['result']['analysis_id'])
            if not analysis or analysis_dict(session,analysis,summary=True)['stale']:return True
            if analysis.manifest.get('population_dataset'):
                from .auto_data import population_choice
                from .population import datasets
                from shapely.geometry import shape
                project=session.get(m.Project,job.project_id)
                selected=population_choice(datasets(),shape(project.territory_geojson))
                if selected and selected['id']!=analysis.manifest['population_dataset']['id']:return True
    return at-(job.updated_at or job.created_at)>=timedelta(hours=hours)


def publish(job_id):
    """Publish queue row and its durable ID in one PostgreSQL transaction."""
    from .jobs import conninfo
    import procrastinate
    try:
        with transaction() as session:
            job=session.scalar(select(m.JobRun).where(m.JobRun.id==job_id).with_for_update())
            if not job or job.cancel_requested or job.state!='queued' or job.queue_id is not None:return
            channel=job.config.get('channel','preparation')
            if channel=='property-city':
                from .auto_data import city_scope
                p=session.get(m.Project,job.project_id);channel+=':'+str(city_scope(p) or job.project_id)
            publisher=procrastinate.App(connector=procrastinate.PsycopgConnector(conninfo=conninfo))
            with publisher.open():
                job.queue_id=publisher.configure_task(name='bestplaces.execute',lock=channel,
                    queueing_lock='preparation:'+job.id,priority=job.config.get('priority',0),
                    connection=session.connection().connection.driver_connection).defer(job_id=job.id)
            job.last_error=None
    except Exception as error:
        with transaction() as session:
            job=session.get(m.JobRun,job_id)
            if job:job.last_error={'kind':'queue_unavailable','message':'Задание сохранено; отправка в очередь будет повторена автоматически. '+str(error)[:160]};job.updated_at=m.now()
        logging.getLogger(__name__).exception('preparation_dispatch_failed job_id=%s',job_id)


def summarise(session,parent):
    jobs=session.scalars(select(m.JobRun).where(m.JobRun.config['parent_id'].astext==parent.id,m.JobRun.kind=='auto_layer').order_by(m.JobRun.created_at.desc())).all()
    latest={}
    for job in jobs:latest.setdefault(job.config['layer'],job)
    layers={}
    for key in LAYERS:
        job=latest.get(key)
        if not job:layers[key]={'status':'queued','data_available':False};continue
        layers[key]={**job.result,'status':job.state if job.state in ACTIVE|{'waiting_dependency'} else job.result.get('status',job.state),
                     'job_id':job.id,'execution_state':job.state,'progress':job.progress,'error':job.last_error,
                     'updated_at':job.updated_at.isoformat(),'depends_on':list(LAYERS[key][3])}
        if job.state in ('failed','partial'):
            delay=6 if job.result.get('status') in ('unsupported_scope','no_public_provider') else min(6,1/12*2**min(6,job.config.get('retry_streak',0)))
            layers[key]['retry_at']=(job.updated_at+timedelta(hours=delay)).isoformat()
    complete=sum(j.state not in ACTIVE|{'waiting_dependency'} for j in latest.values())
    parent.result={'layers':layers,'stage':'Независимая подготовка слоёв','independent_layers':True,
                   'completed_layers':complete,'total_layers':len(LAYERS),'data_layers':sum(bool(r.get('data_available')) for r in layers.values())}
    parent.progress=round(100*complete/len(LAYERS));parent.updated_at=m.now()
    if not parent.cancel_requested:
        parent.state='running' if complete<len(LAYERS) else 'partial' if any(j.state in ('failed','partial') for j in latest.values()) else 'completed'
    return latest


def request(project_id,candidate_id=None,force=False):
    dispatch=[]
    with transaction() as session:
        session.execute(text('SELECT pg_advisory_xact_lock(hashtext(:key))'),{'key':'preparation:'+project_id})
        from .database_reset import maintenance
        if maintenance(session):return {'state':'maintenance'}
        p=session.get(m.Project,project_id)
        if not p or p.archived:return {'state':'cancelled'}
        activation=session.get(m.AppSetting,'auto-data:'+p.id)
        if not activation:activation=m.AppSetting(key='auto-data:'+p.id,value={'enabled':True});session.add(activation)
        if candidate_id:activation.value={**activation.value,'enabled':True,'candidate_id':candidate_id}
        c=session.get(m.Candidate,candidate_id or activation.value.get('candidate_id')) if candidate_id or activation.value.get('candidate_id') else None
        if c and (c.project_id!=p.id or c.properties.get('deleted_at')):c=None
        parent=session.scalar(select(m.JobRun).where(m.JobRun.project_id==p.id,m.JobRun.kind=='auto_data').order_by(m.JobRun.created_at.desc()).limit(1))
        if parent and parent.config.get('preparation_version')==VERSION and parent.config.get('project_revision')==p.revision:
            if parent.cancel_requested and not force:return {'id':parent.id,'state':'cancelled','reused':True}
        else:
            if parent and parent.state in ACTIVE:parent.cancel_requested=True;parent.state='cancelled'
            for old in session.scalars(select(m.JobRun).where(m.JobRun.project_id==p.id,m.JobRun.kind=='auto_layer',m.JobRun.state.in_(list(ACTIVE|{'waiting_dependency'})))):
                old.cancel_requested=True;old.state='cancelled'
            automatic_ids=session.scalars(select(m.JobRun.id).where(m.JobRun.project_id==p.id,m.JobRun.kind=='auto_layer')).all()
            for child in session.scalars(select(m.JobRun).where(m.JobRun.config['_automatic_parent_id'].astext.in_(automatic_ids),m.JobRun.state.in_(list(ACTIVE)))):
                child.cancel_requested=True
            from .project_cache import reuse,research_cache
            reuse(session,p);research_cache(session,p)
            key=f'prepare:{p.id}:{p.revision}:{VERSION}:{parent.id if parent else "first"}'
            parent=m.JobRun(project_id=p.id,kind='auto_data',request_key=key,fingerprint=hashlib.sha256(key.encode()).hexdigest(),
                config={'project_revision':p.revision,'preparation_version':VERSION,'growth_inputs_version':10},state='running')
            session.add(parent);session.flush()
        if force:parent.cancel_requested=False
        latest=summarise(session,parent);at=m.now()
        for layer,(hours,channel,priority,dependencies) in LAYERS.items():
            old=latest.get(layer);scope=phase_scope(layer,p,c)
            if old and old.state=='waiting_dependency' and old.config.get('scope')==scope:
                if dependencies_ready(layer,latest):old.state='queued';old.queue_id=None;dispatch.append(old.id)
                continue
            if not (force and old and old.state in ('cancelled','partial','failed')) and not due(layer,old,scope,at):
                if old and old.state=='queued' and old.queue_id is None:dispatch.append(old.id)
                continue
            if old and old.state in ACTIVE:old.cancel_requested=True
            key=f'layer:{parent.id}:{layer}:{old.id if old else "first"}:{hashlib.sha256(json.dumps(scope,sort_keys=True).encode()).hexdigest()[:12]}'
            cfg={'parent_id':parent.id,'project_id':p.id,'project_revision':p.revision,'layer':layer,'scope':scope,'channel':channel,'priority':priority,
                 'candidate_id':c.id if c else None,'retry_streak':min(6,old.config.get('retry_streak',0)+1) if old and old.state in ('failed','partial') else 0}
            job=m.JobRun(kind='auto_layer',project_id=p.id,config=cfg,request_key=key,fingerprint=hashlib.sha256(json.dumps(cfg,sort_keys=True).encode()).hexdigest(),state='queued')
            session.add(job);session.flush();latest[layer]=job;dispatch.append(job.id)
        summarise(session,parent);response={'id':parent.id,'state':parent.state,'reused':not bool(dispatch),'independent_layers':len(LAYERS)}
    for identity in dispatch:publish(identity)
    return response


def ensure(project_id,candidate_id=None,force=False):
    """Read paths may repair planning, but never fail the screen after data was saved."""
    try:return request(project_id,candidate_id,force)
    except Exception as error:
        logging.getLogger(__name__).exception('preparation_ensure_failed project=%s',project_id)
        return {'state':'retry_pending','reason':str(error)[:250]}


def run(job_id):
    with transaction() as session:
        job=session.get(m.JobRun,job_id);p=session.get(m.Project,job.project_id);parent=session.get(m.JobRun,job.config['parent_id'])
        if not p or p.archived or p.revision!=job.config['project_revision'] or job.cancel_requested or parent.cancel_requested:
            job.state='cancelled';return
        latest=summarise(session,parent)
        if not dependencies_ready(job.config['layer'],latest):
            job.state='waiting_dependency';job.result={'reason':'Ожидаются исходные слои; worker освобождён, задача продолжится автоматически.'};summarise(session,parent);return
    from .preparation_layers import collect
    try:result=collect(job,p)
    except Exception as error:result={'status':'unavailable','reason':str(error)[:500],'data_available':False,'previous_version_preserved':True}
    with transaction() as session:
        current=session.get(m.JobRun,job_id);project=session.get(m.Project,p.id);parent=session.get(m.JobRun,job.config['parent_id'])
        if not current or not parent:return
        if current.cancel_requested or parent.cancel_requested or not project or project.archived or project.revision!=job.config['project_revision']:
            current.state='cancelled'
        else:
            current.result=result;current.progress=100;current.updated_at=m.now()
            missing=result.get('data_available') is False and result.get('status') not in ('plan_preserved','not_applicable','empty_observed')
            current.state='partial' if missing or result.get('status') in ('unavailable','unsupported_scope','no_public_provider','partial','failed') else 'completed'
        summarise(session,parent)
    # Continue newly satisfied dependencies now, rather than waiting for a UI poll.
    ensure(p.id)
