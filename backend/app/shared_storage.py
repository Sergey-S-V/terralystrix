"""API and unprivileged worker share application output directories."""
import os,stat
from pathlib import Path
from uuid import UUID
from .config import settings


def directory(path):
    path=Path(path)
    root=settings.data_dir.resolve()
    if not path.resolve().is_relative_to(root):raise ValueError('Каталог вне рабочего хранилища')
    path.mkdir(parents=True,exist_ok=True)
    if os.name=='posix':
        info=path.stat()
        if os.geteuid()==0:
            if info.st_gid!=10001:os.chown(path,-1,10001)
            if stat.S_IMODE(info.st_mode)!=0o2775:path.chmod(0o2775)
        elif info.st_uid==os.geteuid():path.chmod(0o2775)
    return path


def prepare():
    # Only application-owned output namespaces; no checkout or user documents.
    research=directory(settings.data_dir/'prepared'/'research')
    for project in research.iterdir():
        if not project.is_dir() or project.is_symlink():continue
        try:UUID(project.name)
        except ValueError:continue
        directory(project)
        for kind in project.iterdir():
            if kind.is_dir() and not kind.is_symlink():directory(kind)
    for name in ('construction-public','statistics-refresh','report-statistics','report-inputs'):
        directory(settings.data_dir/'raw'/name)
    for name in ('raw','staging','published','prepared','reports','routing'):
        base=directory(settings.data_dir/name)
        for path in base.rglob('*'):
            if path.is_symlink():continue
            if path.is_dir():directory(path)
            elif os.name=='posix' and os.geteuid()==0 and path.suffix in ('.json','.geojson','.csv','.txt','.pending'):
                os.chown(path,-1,10001);path.chmod(stat.S_IMODE(path.stat().st_mode)|0o060)

def probe():
    """Run from the actual worker UID before consuming any source budget."""
    from uuid import uuid4
    for name in ('raw','staging','published','prepared','reports','routing'):
        path=settings.data_dir/name/('.write-probe-'+uuid4().hex)
        try:path.write_text('ready',encoding='utf-8');path.unlink()
        except OSError as error:raise ValueError('Worker не может писать в '+str(path.parent)+'. Запустите приложение штатным launcher для подготовки прав хранилища.') from error
