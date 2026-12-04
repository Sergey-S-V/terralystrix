import hashlib,json
from datetime import datetime,timezone
from sqlalchemy import select
from .config import settings
from .models import DatasetVersion,JobRun

def preview(session,older_days=90):
    versions=session.scalars(select(DatasetVersion)).all()
    refs={}
    for d in versions:
        path=d.manifest.get('raw_ref')
        if path: refs.setdefault(path,[]).append({'dataset_id':d.id,'active':d.active,'source_id':d.source_id})
    files=[]
    for directory in ('raw','staging'):
        for path in sorted((settings.data_dir/directory).rglob('*')):
            if not path.is_file(): continue
            stat=path.stat();age=(datetime.now(timezone.utc).timestamp()-stat.st_mtime)/86400
            if age<older_days: continue
            relative=str(path.relative_to(settings.data_dir)).replace('\\','/')
            files.append({'path':relative,'bytes':stat.st_size,'mtime_ns':stat.st_mtime_ns,'age_days':round(age,2),'references':refs.get(relative,[]),'effect':'Повторный разбор исходного ответа будет недоступен; опубликованные наблюдения и отчёты сохраняются.'})
    fingerprint=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
    return {'files':files,'confirmation_hash':fingerprint,'older_days':older_days,'policy':'Только явно выбранные raw/staging файлы. База, отчёты, опубликованные наблюдения и backup не удаляются.'}

def delete_selected(session,paths,confirmation_hash,older_days):
    inventory=preview(session,older_days)
    if inventory['confirmation_hash']!=confirmation_hash: raise ValueError('Состав файлов изменился. Повторите предпросмотр.')
    if session.scalar(select(JobRun.id).where(JobRun.state.in_(['queued','running','waiting_retry'])).limit(1)):
        raise ValueError('Сначала дождитесь завершения или отмените задания')
    known={x['path'] for x in inventory['files']}
    if not paths or len(paths)>100 or set(paths)-known: raise ValueError('Выберите до 100 файлов из предпросмотра')
    for relative in paths:
        path=(settings.data_dir/relative).resolve()
        root=settings.data_dir.resolve()
        if not path.is_relative_to(root) or path.relative_to(root).parts[0] not in ('raw','staging'):
            raise ValueError('Путь вне разрешённого каталога')
    for relative in paths: (settings.data_dir/relative).unlink()
    return {'deleted':paths,'history_and_reports':'preserved'}
