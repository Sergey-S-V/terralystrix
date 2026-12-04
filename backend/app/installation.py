"""Bind one database to one file store; expose a reproducible code fingerprint."""
import hashlib,json,ntpath,os
from functools import lru_cache
from pathlib import Path
from uuid import UUID,uuid4
from sqlalchemy import text
from .config import settings

def owner(value):
    return ntpath.normcase(ntpath.normpath(value)) if ':' in value[:3] or value.startswith('\\') else str(Path(value).resolve())

def validate_binding(binding,identity,workspace):
    if binding and (binding.get('storage_id')!=identity or (binding.get('workspace') and owner(binding['workspace'])!=owner(workspace))):
        raise ValueError('Установка принадлежит другой рабочей папке или хранилищу. Запустите её из исходной папки; для отдельной копии используйте отдельное имя установки и новую базу.')

def storage_identity():
    path=settings.data_dir/'.installation.json'
    if not path.exists():
        identity=str(uuid4())
        try:
            with path.open('x',encoding='utf-8') as out:json.dump({'storage_id':identity},out)
        except FileExistsError:pass
    record=json.loads(path.read_text(encoding='utf-8'));UUID(record['storage_id'])
    return record['storage_id']

def verify(connection,*,claim=False):
    workspace=os.environ.get('INSTANCE_WORKSPACE','').strip()
    if not workspace:raise ValueError('Не задан владелец установки. Запустите infra/bestplaces.ps1 Start из основной папки проекта.')
    identity=storage_identity()
    exists=connection.scalar(text("SELECT to_regclass('app_setting')"))
    binding=connection.scalar(text("SELECT value FROM app_setting WHERE key='installation'")) if exists else None
    validate_binding(binding,identity,workspace)
    if claim and exists:
        payload=json.dumps({'storage_id':identity,'workspace':workspace})
        connection.execute(text("INSERT INTO app_setting (key,value) VALUES ('installation',CAST(:value AS jsonb)) ON CONFLICT (key) DO NOTHING"),{'value':payload})
        validate_binding(connection.scalar(text("SELECT value FROM app_setting WHERE key='installation'")),identity,workspace)
    return {'storage_id':identity,'workspace':workspace,'build_fingerprint':fingerprint()}

@lru_cache(maxsize=1)
def fingerprint():
    root=Path(__file__).parent;digest=hashlib.sha256()
    for path in sorted([*root.rglob('*.py'),root/'category_registry.json']):
        digest.update(path.relative_to(root).as_posix().encode()+b'\0');digest.update(path.read_bytes())
    return digest.hexdigest()

def summary():
    return {'workspace':os.environ.get('INSTANCE_WORKSPACE'),'storage_id':storage_identity(),'build_fingerprint':fingerprint()}
