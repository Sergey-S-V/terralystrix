import hashlib,json,logging,time
import procrastinate
from sqlalchemy import select
from sqlalchemy.engine import make_url
from .config import settings
from .db import transaction
from .models import JobRun,JobCheckpoint,Project,now
from .adapters import AdapterError

conninfo=make_url(settings.database_url).set(drivername='postgresql').render_as_string(hide_password=False)
queue=procrastinate.App(connector=procrastinate.PsycopgConnector(conninfo=conninfo),worker_defaults={'concurrency':1})
logger=logging.getLogger('bestplaces.jobs')

@queue.task(name='bestplaces.execute',retry=procrastinate.RetryStrategy(max_attempts=3,wait=5,exponential_wait=5,retry_exceptions={AdapterError}))
def execute(job_id: str):
    with transaction() as session:
        from .database_reset import maintenance
        if maintenance(session):
            job=session.get(JobRun,job_id)
            if job:job.state='cancelled';job.cancel_requested=True
            return
        job=session.get(JobRun,job_id)
        if not job or job.state in ('completed','cancelled'): return
        if job.project_id:
            project=session.get(Project,job.project_id)
            if not project or project.archived:job.state='cancelled';job.cancel_requested=True;return
        if job.cancel_requested: job.state='cancelled'; return
        job.state='running'; job.updated_at=now()
        kind=job.kind
    started=time.monotonic()
    logger.info('job_id=%s step=start kind=%s adapter=%s',job_id,kind,job.config.get('source','none'))
    try:
        if kind=='collect':
            from .datasets import collect
            collect(job_id)
        elif kind=='analyse':
            from .analyses import analyse
            analyse(job_id)
        elif kind=='source_compare':
            from .source_comparisons import compare_sources
            compare_sources(job_id)
        elif kind=='catalogue_changes':
            from .catalogue_changes import compare
            compare(job_id)
        elif kind=='route_matrix':
            from .route_matrices import calculate_matrix
            calculate_matrix(job_id)
        elif kind=='property_collect':
            from .property_jobs import run
            run(job_id)
        elif kind=='auto_data':
            from .auto_data import run
            run(job_id)
        elif kind=='auto_layer':
            from .preparation import run
            run(job_id)
        elif kind=='business_opportunities':
            from .business_routes import run
            run(job_id)
        elif kind=='report_prepare':
            from .report_preparation import run
            run(job_id)
        elif kind=='browser_collect':
            from .browser_jobs import run
            run(job_id)
        elif kind=='import': run_import(job_id)
        elif kind=='backup':
            # Drain legacy queued requests without creating archives or taking the barrier.
            with transaction() as session:
                job=session.scalar(select(JobRun).where(JobRun.id==job_id).with_for_update())
                job.state='cancelled'; job.result={'reason':'Резервное копирование удалено из приложения'}; job.updated_at=now()
        else: raise ValueError('Неизвестный тип задания')
    except AdapterError as error:
        with transaction() as session:
            job=session.get(JobRun,job_id)
            attempts=job.counts.get('attempts',0)+1
            job.counts={**job.counts,'attempts':attempts}
            retry=error.kind in ('transient_network','rate_limited') and attempts<3 and not job.cancel_requested
            job.state='cancelled' if job.cancel_requested else 'waiting_retry' if retry else 'waiting_user' if error.kind=='access_required' else 'partial' if error.kind=='resource_limit' else 'failed'
            job.last_error={'kind':error.kind,'message':str(error)}; job.updated_at=now()
            staging=session.get(JobCheckpoint,(job_id,'staging'))
            if staging:
                from .models import DatasetVersion
                dataset=session.get(DatasetVersion,staging.value['dataset_id'])
                if dataset and not dataset.active:
                    dataset.status=job.state
                    dataset.manifest={**dataset.manifest,'completion':'incomplete','errors':[job.last_error],'uncompleted_categories':dataset.manifest.get('categories',[])}
        logger.warning('job_id=%s step=adapter_error kind=%s',job_id,error.kind)
        if retry:
            if job.config.get('_automatic_parent_id'):
                # The persistent phase owns retry scheduling. An inline child
                # must not occupy a worker slot while sleeping for Retry-After.
                with transaction() as session:
                    child=session.get(JobRun,job_id);child.state='partial'
                return
            pause=max(error.retry_after,int(job.config.get('budget',{}).get('pause_seconds',1)))
            for _ in range(pause):
                with transaction() as session:
                    if session.get(JobRun,job_id).cancel_requested: return
                time.sleep(1)
            raise
    except Exception as error:
        with transaction() as session:
            job=session.get(JobRun,job_id); job.state='cancelled' if job.cancel_requested else 'failed'
            # Keep the concrete exception in the UI.  The old generic text made
            # every failure look identical and forced a terminal lookup.
            job.last_error={'kind':type(error).__name__,'message':str(error)[:500] or 'Ошибка обработки. См. журнал worker'}
            job.updated_at=now()
        import traceback
        location=traceback.extract_tb(error.__traceback__)[-1]
        logger.exception('job_id=%s step=failed error_type=%s location=%s:%s',job_id,type(error).__name__,location.name,location.lineno)
    finally:
        with transaction() as session:
            current=session.get(JobRun,job_id)
            if current is None:return
            from .notifications import job_event
            job_event(session,current)
            logger.info('job_id=%s step=finished state=%s elapsed_seconds=%.3f counts=%s',job_id,current.state,time.monotonic()-started,current.counts)

def enqueue(kind,config,project_id=None,*,dispatch=True):
    if kind=='backup':raise ValueError('Резервное копирование удалено из приложения')
    key=config['request_key']; fingerprint=hashlib.sha256(json.dumps({'kind':kind,'config':config},sort_keys=True).encode()).hexdigest()
    with transaction() as session:
        from .database_reset import maintenance
        if maintenance(session):raise ValueError('Подготовлен полный сброс; новые задания остановлены')
        if project_id:
            project=session.get(Project,project_id)
            if not project or project.archived:raise ValueError('Проект удалён или не найден')
        # Serialise identical keys across concurrent HTTP requests.
        session.execute(__import__('sqlalchemy').text('SELECT pg_advisory_xact_lock(hashtext(:key))'),{'key':key})
        previous=session.scalar(select(JobRun).where(JobRun.request_key==key))
        if previous:
            if previous.fingerprint!=fingerprint: raise ValueError('Ключ уже использован с другими параметрами')
            if not (dispatch and previous.state=='failed' and previous.last_error and previous.last_error.get('kind')=='queue_unavailable' and previous.queue_id is None):return previous
            job=previous;job.state='queued';job.last_error=None
        else:
            if project_id and not session.get(Project,project_id): raise ValueError('Проект не найден')
            job=JobRun(kind=kind,config=config,project_id=project_id,request_key=key,fingerprint=fingerprint,state='queued' if dispatch else 'waiting_browser')
            session.add(job); session.flush()
        job_id=job.id
        if not dispatch:return job
    try:
        # A periodic task runs inside the worker's async App. Opening/closing
        # that same connector here corrupts its pool; use an independent publisher.
        publisher=procrastinate.App(connector=procrastinate.PsycopgConnector(conninfo=conninfo))
        channel='public-osm' if kind=='collect' and config.get('source')=='osm' else 'analysis-cpu' if kind in ('analyse','business_opportunities') else 'legacy-project:'+str(project_id or 'global')
        if kind=='property_collect':channel='property-city:'+str(config.get('city',project_id))
        with publisher.open():queue_id=publisher.configure_task(name='bestplaces.execute',lock=channel,queueing_lock='job:'+job_id).defer(job_id=job_id)
        with transaction() as session:
            job=session.get(JobRun,job_id); job.queue_id=queue_id
            return job
    except Exception:
        with transaction() as session:
            job=session.get(JobRun,job_id); job.state='failed'; job.last_error={'kind':'queue_unavailable','message':'Очередь временно недоступна. Автоматическая проверка повторит отправку.'}
        raise

def run_import(job_id):
    from .imports import read_table,validate_rows
    from .projects import save_candidate
    from .datasets import checkpoint
    with transaction() as session:
        job=session.get(JobRun,job_id); config=job.config; project=session.get(Project,job.project_id)
        job.state='running'; job.updated_at=now()
        old=session.get(JobCheckpoint,(job_id,'import')); offset=old.value['offset'] if old else 0
    path=settings.data_dir/'staging'/config['file_id']
    meta=json.loads(path.with_suffix('.meta.json').read_text(encoding='utf-8'))
    _,rows=read_table(path.read_bytes(),meta['extension'])
    valid,errors,warnings=validate_rows(rows,config['mapping'],project.territory_geojson,config['kind'],config['input_crs'],config.get('coordinate_overrides'))
    for i in range(offset,len(valid),100):
        with transaction() as session:
            job=session.get(JobRun,job_id)
            if job.cancel_requested: job.state='cancelled'; return
            project=session.get(Project,job.project_id)
            created=job.counts.get('created',0)
            for row in valid[i:i+100]:
                candidate,is_new=save_candidate(session,project,row['values']); created+=int(is_new)
                if is_new:
                    candidate.properties={**candidate.properties,'import_origin':{'file_id':config['file_id'],'row':row['row'],'checksum':meta['checksum'],'imported_at':now().isoformat(),'original_coordinate':row['original_coordinate'],'coordinate_confirmed':row['coordinate_confirmed']}}
            checkpoint(session,job_id,'import',{'offset':i+len(valid[i:i+100])})
            job.counts={'processed':i+len(valid[i:i+100]),'created':created,'errors':len(errors)}
            job.progress=int(100*(i+len(valid[i:i+100]))/max(1,len(valid))); job.updated_at=now()
    with transaction() as session:
        job=session.scalar(select(JobRun).where(JobRun.id==job_id).with_for_update())
        job.state='cancelled' if job.cancel_requested else 'partial' if errors else 'completed'
        job.result={'errors':errors,'warnings':warnings}; job.progress=100

@queue.periodic(cron='* * * * *')
@queue.task(name='bestplaces.recover',queueing_lock='bestplaces.recover')
async def recover(timestamp):
    for job in await queue.job_manager.get_stalled_jobs(seconds_since_heartbeat=30):
        await queue.job_manager.retry_job(job)

@queue.task(name='bestplaces.daily_backup',queueing_lock='bestplaces.daily_backup',priority=5)
def retired_backup(timestamp):
    """No periodic registration; safely drain jobs already stored by old workers."""
    return

@queue.periodic(cron='* * * * *')
@queue.task(name='bestplaces.local_notifications',queueing_lock='bestplaces.local_notifications')
def local_notifications(timestamp):
    from .collection_progress import heartbeat
    heartbeat()
    from .property_jobs import resume_pending
    resume_pending()
    from .models import AnalysisRun
    from .notifications import emit
    from .main import analysis_dict
    with transaction() as session:
        for project in session.scalars(select(Project).where(Project.archived.is_(False))):
            latest=session.scalar(select(AnalysisRun).where(AnalysisRun.project_id==project.id).order_by(AnalysisRun.created_at.desc()).limit(1))
            if latest and analysis_dict(session,latest,summary=True)['stale']:
                emit(session,project.id,'stale:'+latest.id,{'kind':'stale_analysis','analysis_id':latest.id,'title':'Последний расчёт устарел','message':'Изменились входы или версия алгоритма. Сохранённый снимок доступен; запустите новый расчёт.'})

def due_source_config(config,latest_job,at):
    hours=config.fields.get('refresh_hours')
    return bool(config.enabled and hours and (latest_job is None or (latest_job.state not in ('queued','running','waiting_retry') and (at-latest_job.created_at).total_seconds()>=hours*3600)))

@queue.periodic(cron='*/5 * * * *')
@queue.task(name='bestplaces.scheduled_collections',queueing_lock='bestplaces.scheduled_collections')
def scheduled_collections(timestamp):
    from .models import AdapterConfig,DatasetVersion
    from .schemas import CollectionIn
    configs=[];auto_projects=[];seen=set();at=now()
    with transaction() as session:
        configured_osm=set()
        for row in session.scalars(select(AdapterConfig).order_by(AdapterConfig.version.desc())):
            project_id=row.fields['project_id'];key=(project_id,row.source_id)
            if key in seen:continue
            seen.add(key);project=session.get(Project,project_id)
            if not project or project.archived:continue
            if row.source_id=='osm':configured_osm.add(project_id)
            latest=session.scalar(select(JobRun).where(JobRun.project_id==project_id,JobRun.kind=='collect',JobRun.config['source'].astext==row.source_id).order_by(JobRun.created_at.desc()).limit(1))
            if due_source_config(row,latest,at):configs.append((row,project))
        # OSM is a public, bounded fallback. Refresh it weekly even when the
        # user has never opened source settings; no URL or manual source entry
        # is required for the default project catalogue.
        for project in session.scalars(select(Project).where(Project.archived.is_(False))):
            if project.id in configured_osm:continue
            automatic=session.scalar(select(JobRun).where(JobRun.project_id==project.id,JobRun.kind=='auto_data').order_by(JobRun.created_at.desc()).limit(1))
            if automatic and automatic.config.get('preparation_version') and automatic.config.get('project_revision')==project.revision:continue
            dataset=session.scalar(select(DatasetVersion).where(DatasetVersion.project_id==project.id,DatasetVersion.source_id=='osm',DatasetVersion.active.is_(True)).order_by(DatasetVersion.created_at.desc()).limit(1))
            latest=session.scalar(select(JobRun).where(JobRun.project_id==project.id,JobRun.kind=='collect',JobRun.config['source'].astext=='osm').order_by(JobRun.created_at.desc()).limit(1))
            dataset_old=dataset is None or (at-dataset.created_at).total_seconds()>=168*3600
            job_idle=latest is None or latest.state not in ('queued','running','waiting_retry')
            job_old=latest is None or (at-latest.created_at).total_seconds()>=168*3600
            if dataset_old and job_idle and job_old:auto_projects.append(project)
    for row,project in configs:
        period=int(at.timestamp()//(row.fields['refresh_hours']*3600))
        requested=CollectionIn(project_id=project.id,source=row.source_id,mode=row.fields.get('mode','saved'),categories=row.fields.get('categories',[]),budget=row.fields['budget'],request_key=f'schedule:{row.id}:{period}').model_dump()
        config={**requested,'requested_config':requested,'adapter_config_id':row.id,'adapter_config_version':row.version,'territory':project.territory_geojson,'project_revision':project.revision,'analysis_crs':project.analysis_crs,'scheduled':True}
        enqueue('collect',config,project.id)
    for project in auto_projects:
        enqueue('collect',{'project_id':project.id,'source':'osm','mode':'live','categories':[],'budget':{'max_requests':3,'max_bytes':16*1024*1024,'max_seconds':120,'max_records':10000,'pause_seconds':1},'request_key':f'auto-osm:{project.id}:{int(at.timestamp()//(168*3600))}','territory':project.territory_geojson,'project_revision':project.revision,'analysis_crs':project.analysis_crs,'scheduled':True,'automatic_fallback':True},project.id)

@queue.periodic(cron='* * * * *')
@queue.task(name='bestplaces.automatic_data',queueing_lock='bestplaces.automatic_data')
def automatic_data(timestamp):
    from .auto_data import request
    from .models import AppSetting
    with transaction() as session:
        projects=session.scalars(select(Project).where(Project.archived.is_(False))).all()
    for project in projects:
        try:request(project.id)
        except Exception:logger.exception('project_id=%s step=automatic_data_schedule',project.id)
