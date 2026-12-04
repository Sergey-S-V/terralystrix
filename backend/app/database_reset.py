"""Explicit full reset with a maintenance barrier and retained installation identity."""
import secrets,shutil,json,time
from pathlib import Path
from fastapi import APIRouter,HTTPException
from sqlalchemy import select,text,inspect
from pydantic import BaseModel,ConfigDict
from .db import Session,Base
from .config import settings
from . import models as m
router=APIRouter(prefix='/api/storage/reset',tags=['Full reset'])
KEY='full-reset'
PHRASE='УДАЛИТЬ ВСЕ ДАННЫЕ'

def maintenance(session):
    row=session.get(m.AppSetting,KEY)
    return bool(row and row.value.get('active'))

def busy(session):
    return list(session.scalars(select(m.JobRun).where(m.JobRun.state.in_(['running','finalizing']),m.JobRun.kind!='browser_sweep')))

def routing_busy():
    root=settings.data_dir
    try:
        heartbeat=json.loads((root/'.routing-heartbeat').read_text())
        live=time.time()-heartbeat['last_seen']<120
    except (OSError,ValueError,KeyError):return False
    try:return live and (root/'.routing-maintenance').read_text()!=(root/'.routing-idle').read_text()
    except OSError:return live

@router.get('')
def status():
    with Session() as session:
        row=session.get(m.AppSetting,KEY);jobs=busy(session)
        if row and row.value.get('active') and routing_busy():jobs.append('routing')
        return {'prepared':bool(row and row.value.get('active')),'token':row.value.get('token') if row else None,'active_jobs':len(jobs),'can_reset':bool(row and row.value.get('active') and not jobs),'projects':session.scalar(select(__import__('sqlalchemy').func.count()).select_from(m.Project)),'policy':'Полностью очищаются все данные приложения и собранные файлы. Схема, PostGIS и идентификатор установки сохраняются для нового запуска.'}

@router.post('/prepare')
def prepare():
    with Session() as session,session.begin():
        session.execute(text('SELECT pg_advisory_xact_lock(1001)'))
        row=session.get(m.AppSetting,KEY)
        if not row:row=m.AppSetting(key=KEY,value={});session.add(row)
        row.value={'active':True,'token':row.value.get('token') or secrets.token_urlsafe(32)}
        (settings.data_dir/'.routing-maintenance').write_text(row.value['token'])
        for job in session.scalars(select(m.JobRun).where(m.JobRun.state.in_(['queued','running','finalizing','waiting_browser','waiting_user','waiting_retry']))):
            job.cancel_requested=True
            if job.state not in ('running','finalizing') or job.kind=='browser_sweep':job.state='cancelled'
    return status()

@router.post('/cancel')
def cancel():
    with Session() as session,session.begin():
        row=session.get(m.AppSetting,KEY)
        if row:session.delete(row)
        (settings.data_dir/'.routing-maintenance').unlink(missing_ok=True)
    return {'cancelled':True}

class Confirm(BaseModel):
    model_config=ConfigDict(extra='forbid')
    token:str
    phrase:str

def clear_files(root):
    root=Path(root).resolve()
    if root.parent==root or not (root/'.installation.json').is_file():raise ValueError('Не подтверждён корень файлов этой установки')
    for path in root.iterdir():
        if path.name in ('.installation.json','.routing-maintenance'):continue
        # Do not follow directory links into another workspace.
        if path.is_symlink():path.unlink();continue
        if path.resolve().parent!=root:raise ValueError('Файл находится вне хранилища установки')
        if path.is_dir():shutil.rmtree(path)
        else:path.unlink()
    from .shared_storage import prepare
    prepare()

def clear_database(session):
    installation=session.get(m.AppSetting,'installation')
    identity=dict(installation.value) if installation else None
    if not identity:raise ValueError('Не подтверждён идентификатор установки')
    names=set(Base.metadata.tables)
    present=set(inspect(session.get_bind()).get_table_names())
    names |= {name for name in present if name.startswith('procrastinate_') and name not in ('procrastinate_workers',)}
    quoted=', '.join('"'+n.replace('"','""')+'"' for n in sorted(names&present))
    session.execute(text('TRUNCATE '+quoted+' RESTART IDENTITY CASCADE'))
    session.expire_all()
    session.execute(__import__('sqlalchemy').insert(m.AppSetting).values(key='installation',value=identity))
    (settings.data_dir/'.installation.json').write_text(__import__('json').dumps({'storage_id':identity['storage_id']}),encoding='utf-8')

@router.post('/confirm')
def confirm(values:Confirm):
    with Session() as session,session.begin():
        if not session.scalar(text('SELECT pg_try_advisory_xact_lock(1001)')):raise HTTPException(409,'Сохраняются данные. Дождитесь завершения операции.')
        row=session.get(m.AppSetting,KEY)
        if not row or not row.value.get('active') or not secrets.compare_digest(str(row.value.get('token','')),values.token) or values.phrase!=PHRASE:raise HTTPException(409,'Подготовьте сброс и введите точную фразу подтверждения')
        if busy(session) or routing_busy():raise HTTPException(409,'Сборы и дорожный движок ещё завершаются. Полный сброс пока заблокирован.')
        clear_files(settings.data_dir)
        clear_database(session)
    (settings.data_dir/'.routing-maintenance').unlink(missing_ok=True)
    return {'reset':True,'data_deleted':True,'schema_preserved':True}
