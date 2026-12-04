"""Directed time matrices with immutable input snapshots and explicit unreachable cells."""
import hashlib,json,math
from shapely.geometry import shape,box,Point
from pyproj import Geod
from sqlalchemy import select
from .adapters import AdapterError
from .db import transaction,read_snapshot
from .models import JobRun,Project,Candidate,RouteMatrix,now
from .projects import candidate_dict
from .routing import graph_manifest,graph_request
from .analyses import advance

ALGORITHM='directed-valhalla-matrix/1'
def normalize_matrix(response,source_count,target_count):
    if response.get('units')!='kilometers':raise AdapterError('schema_changed','Неизвестные единицы матрицы Valhalla')
    raw=response.get('sources_to_targets')
    if not isinstance(raw,list):raise AdapterError('schema_changed','Нет массива матрицы')
    cells=[c for row in raw for c in row] if raw and isinstance(raw[0],list) else raw
    result=[[None for _ in range(target_count)] for _ in range(source_count)]
    for cell in cells:
        if not isinstance(cell,dict):raise AdapterError('schema_changed','Некорректная ячейка матрицы')
        a,b=cell.get('from_index'),cell.get('to_index')
        if type(a)!=int or type(b)!=int or not 0<=a<source_count or not 0<=b<target_count or result[a][b] is not None:raise AdapterError('schema_changed','Некорректные/повторные индексы матрицы')
        seconds=cell.get('time');kilometers=cell.get('distance')
        if seconds is None and kilometers is None:
            normalized={'reachable':False,'seconds':None,'meters':None,'status':'unreachable_or_distance_limit'}
        elif any(type(x) not in (int,float) or not math.isfinite(x) or x<0 for x in (seconds,kilometers)):
            raise AdapterError('schema_changed','Некорректное время/расстояние матрицы')
        else:normalized={'reachable':True,'seconds':seconds,'meters':round(kilometers*1000,3),'status':'route_found'}
        result[a][b]=normalized
    if any(cell is None for row in result for cell in row):raise AdapterError('schema_changed','Матрица неполна: отсутствуют ячейки')
    return result

def snapped_points(response,field,inputs):
    snapped=response.get(field)
    if not isinstance(snapped,list) or len(snapped)!=len(inputs):raise AdapterError('schema_changed','Неполный список привязки матрицы')
    points=[];geod=Geod(ellps='WGS84')
    for actual,original in zip(snapped,inputs):
        lon,lat=actual.get('lon'),actual.get('lat')
        if any(type(x) not in (int,float) or not math.isfinite(x) for x in (lon,lat)) or not(-180<=lon<=180 and -90<=lat<=90):raise AdapterError('schema_changed','Некорректная привязка матрицы')
        distance=abs(geod.inv(original['lon'],original['lat'],lon,lat)[2])
        if distance>100.5:raise AdapterError('routing_unavailable','Привязка матрицы дальше 100 м; уточните вход')
        points.append({'lon':lon,'lat':lat,'snap_distance_m':round(distance,2)})
    return points

def calculate_matrix(job_id):
    with transaction() as session:
        job=session.get(JobRun,job_id)
        if job.cancel_requested:job.state='cancelled';return
        config=dict(job.config);project_id=job.project_id
    if not advance(job_id,5,0):return
    graph=graph_manifest(project_id,config.get('graph_id'))
    with read_snapshot() as session:
        project=session.get(Project,project_id)
        ids=set(config['source_ids']+config['target_ids'])
        points={p.id:candidate_dict(session,p) for p in session.scalars(select(Candidate).where(Candidate.properties['deleted_at'].astext.is_(None),Candidate.project_id==project_id,Candidate.id.in_(ids)))}
        if len(points)!=len(ids):raise ValueError('Точка не найдена в проекте')
        sources=[points[i] for i in config['source_ids']];targets=[points[i] for i in config['target_ids']]
        manifest={'project_id':project_id,'project_revision':project.revision,'territory':project.territory_geojson,'algorithm_version':ALGORITHM,'graph_version':graph['id'],'graph_manifest':{k:v for k,v in graph.items() if k!='tiles'},'parameters':config,'parameters_hash':hashlib.sha256(json.dumps({k:v for k,v in config.items() if k!='request_key'},sort_keys=True).encode()).hexdigest(),'sources':sources,'targets':targets,'input_consistency':'PostgreSQL read-only REPEATABLE READ snapshot','created_at':now().isoformat()}
    coverage=shape(graph['coverage']) if graph.get('coverage') else box(*graph['bbox'])
    def origins(rows):
        result=[]
        for row in rows:
            origin=row['entrance'] or {'lon':row['lon'],'lat':row['lat']}
            if not coverage.covers(Point(origin['lon'],origin['lat'])):raise AdapterError('routing_unavailable','Точка матрицы вне подготовленного графа')
            result.append({**origin,'radius':50,'search_cutoff':100})
        return result
    source_origins=origins(sources);target_origins=origins(targets)
    body={'sources':source_origins,'targets':target_origins,'costing':config['mode'],'units':'kilometers','verbose':True,'costing_options':{'pedestrian':{'walking_speed':config['walking_speed_kmh']}} if config['mode']=='pedestrian' else {'auto':{'speed_types':['freeflow','constrained']}}}
    if config.get('max_distance_m') is not None:body['expansion_max_distance']=config['max_distance_m']
    if not advance(job_id,20,0):return
    response=graph_request(graph,'sources_to_targets',body)
    cells=normalize_matrix(response,len(sources),len(targets))
    snapped_sources=snapped_points(response,'sources',source_origins);snapped_targets=snapped_points(response,'targets',target_origins)
    if graph_manifest(graph_id=graph['id'])['id']!=graph['id']:raise ValueError('Граф изменился во время расчёта матрицы')
    if not advance(job_id,90,len(sources)):return
    manifest.update({'engine_algorithm':response.get('algorithm'),'mode':config['mode'],'speed_model':'walking speed with graph penalties' if config['mode']=='pedestrian' else 'Valhalla static freeflow/constrained; no current/predicted traffic','warnings':response.get('warnings',[]),'units':{'time':'seconds','distance':'meters'},'directed':True,'input_sources':source_origins,'input_targets':target_origins,'snapped_sources':snapped_sources,'snapped_targets':snapped_targets,'snap_search_cutoff_m':100,'limitations':['Матрица сохраняет направления; обратный путь может отличаться','Привязка к дороге может изменить сторону улицы; проверьте вход','null означает путь не найден либо превышен заданный лимит, а не нулевое время','Дорожный граф ограничен опубликованным вырезом; маршрут может потребовать расширения графа']})
    with transaction() as session:
        job=session.scalar(select(JobRun).where(JobRun.id==job_id).with_for_update())
        if job.cancel_requested:job.state='cancelled';return
        matrix=RouteMatrix(project_id=project_id,manifest=manifest,result={'cells':cells,'reachable_pairs':sum(c['reachable'] for row in cells for c in row),'unreachable_pairs':sum(not c['reachable'] for row in cells for c in row)})
        session.add(matrix);session.flush();job.result={'matrix_id':matrix.id};job.state='completed';job.progress=100;job.updated_at=now()

def matrix_dict(session,row):
    from .config import settings
    manifest=row.manifest;project=session.get(Project,row.project_id)
    stale=project.revision!=manifest['project_revision'] or manifest['algorithm_version']!=ALGORITHM
    from .routing_registry import configured
    try:stale=stale or configured(row.project_id,session=session)['id']!=manifest['graph_version']
    except (OSError,ValueError,KeyError,AdapterError):stale=True
    for saved in manifest['sources']+manifest['targets']:
        current=session.get(Candidate,saved['id'])
        if not current or current.revision!=saved['revision']:stale=True
    return {'id':row.id,'project_id':row.project_id,'manifest':manifest,'result':row.result,'stale':stale,'created_at':row.created_at.isoformat()}
