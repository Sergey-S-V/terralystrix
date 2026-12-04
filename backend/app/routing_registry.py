"""Prepared local graph directories and internal engines, selected per project."""
import json,re
from pathlib import Path
from shapely.geometry import shape,box
from .config import settings
from .adapters import AdapterError

def load_entry(directory,service,name):
    folder=(settings.data_dir/directory).resolve()
    if not folder.is_relative_to((settings.data_dir/'published').resolve()) or not re.fullmatch(r'routing(?:-[a-z0-9-]{1,40})?',service):raise ValueError('Неверный внутренний движок или каталог графа')
    manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
    return {**manifest,'engine_service':service,'registry_directory':directory,'registry_name':name}

def entries():
    rows=[]
    if (settings.data_dir/settings.routing_graph_dir/'manifest.json').exists():rows.append(load_entry(settings.routing_graph_dir,'routing','Основной подготовленный граф'))
    path=settings.data_dir/'published/routing-engines.json'
    for entry in json.loads(path.read_text(encoding='utf-8')) if path.exists() else []:
        rows.append(load_entry(entry['directory'],entry['service'],entry['name']))
    for manifest in sorted((settings.data_dir/'published/routing-auto').glob('auto-*/manifest.json')):
        rows.append(load_entry(manifest.parent.relative_to(settings.data_dir).as_posix(),'routing-auto','Автоматически подготовленные дороги OSM'))
    return rows

def coverage(manifest):return shape(manifest['coverage']) if manifest.get('coverage') else box(*manifest['bbox'])

def choose(rows,territory=None,preferred=None):
    if preferred:
        row=next((r for r in rows if r['id']==preferred),None)
        if row is None:raise AdapterError('routing_unavailable','Выбранная версия графа отсутствует в локальном реестре')
        if territory is not None and not coverage(row).intersects(territory):raise ValueError('Этот граф не относится к рабочей зоне проекта')
        return row
    if territory is None:
        if rows:return rows[0]
    else:
        center=territory.representative_point()
        matches=[r for r in rows if coverage(r).covers(center)]
        if matches:
            from datetime import datetime
            def epoch(row):
                try:return datetime.fromisoformat(str(row.get('source',{}).get('data_epoch')).replace('Z','+00:00')).timestamp()
                except (TypeError,ValueError):return 0
            return sorted(matches,key=lambda r:(not coverage(r).covers(territory),-epoch(r),coverage(r).area,str(r.get('id',''))))[0]
    raise AdapterError('routing_unavailable','Для этой рабочей зоны дорожный граф не подготовлен')

def configured(project_id=None,*,graph_id=None,session=None):
    if session is None:
        from .db import Session
        with Session() as opened:return configured(project_id,graph_id=graph_id,session=opened)
    territory=None;preferred=graph_id
    if project_id:
        from .models import Project,AppSetting
        project=session.get(Project,project_id)
        if not project:raise ValueError('Проект не найден')
        territory=shape(project.territory_geojson)
        saved=session.get(AppSetting,'routing:'+project_id)
        if not preferred and saved:preferred=saved.value.get('graph_id')
    return choose(entries(),territory,preferred)
