"""Fixed internal Valhalla endpoint; unavailable routing never becomes a radius."""
import json
from pathlib import Path
import httpx
from shapely.geometry import shape,box,Point
from .adapters import AdapterError
from .config import settings

def request(action,body=None,service='routing',graph_key=None):
 if action not in ('status','isochrone','sources_to_targets','route'):raise ValueError('Неизвестное действие маршрутизации')
 import re
 if not re.fullmatch(r'routing(?:-[a-z0-9-]{1,40})?',service):raise ValueError('Неверное имя внутреннего движка')
 try:
  with httpx.Client(timeout=15,trust_env=False) as client:
   if graph_key is not None and not re.fullmatch(r'auto-[a-f0-9]{24}',graph_key):raise ValueError('Неверная версия автоматического графа')
   suffix='?graph='+graph_key if graph_key else ''
   with client.stream('POST' if body else 'GET','http://'+service+':8002/'+action+suffix,json=body) as response:
    if response.status_code!=200:raise AdapterError('routing_unavailable','Valhalla не смог построить маршрут/зону; проверьте граф и параметры')
    content=bytearray()
    for chunk in response.iter_bytes():
     content.extend(chunk)
     if len(content)>4*1024*1024:raise AdapterError('resource_limit','Ответ Valhalla превышает 4 MB')
    return json.loads(content)
 except (httpx.HTTPError,OSError) as error:raise AdapterError('routing_unavailable','Valhalla недоступен. Запустите подготовленный профиль routing; радиус не подставлен.') from error

def graph_request(graph,action,body=None):
 service=graph.get('engine_service','routing')
 if service=='routing-auto':return request(action,body,service=service,graph_key=graph['id'])
 return request(action,body) if service=='routing' else request(action,body,service=service)

def graph_manifest(project_id=None,graph_id=None):
 from .routing_registry import configured,entries,coverage
 try:
  manifest=configured(project_id,graph_id=graph_id)
 except Exception:
  manifest=None
 candidates=[manifest] if manifest else []
 if project_id:
  from .db import Session
  from .models import Project
  with Session() as session:
   project=session.get(Project,project_id)
   territory=shape(project.territory_geojson) if project else None
  candidates.extend(row for row in entries() if row.get('id') not in {x.get('id') for x in candidates} and (territory is None or coverage(row).intersects(territory)))
 else:
  candidates.extend(row for row in entries() if row.get('id') not in {x.get('id') for x in candidates})
 errors=[]
 for candidate in candidates:
  try:
   status=graph_request(candidate,'status')
   if status.get('version')!=candidate['engine_version']:raise AdapterError('routing_unavailable','Версия Valhalla не совпала с паспортом графа')
   if status.get('tileset_last_modified')!=candidate.get('tileset_last_modified'):raise AdapterError('routing_unavailable','Загруженный граф не совпал с паспортом; перезапустите профиль routing')
   return candidate
  except (AdapterError,OSError,KeyError) as error:
   errors.append(str(error))
 raise AdapterError('routing_unavailable','Все подходящие дорожные графы недоступны: '+'; '.join(errors[:3]))

def isochrone(center,mode,minutes,walking_speed,graph):
 coverage=shape(graph['coverage']) if graph.get('coverage') else box(*graph['bbox'])
 if not coverage.covers(Point(center['lon'],center['lat'])):raise AdapterError('routing_unavailable','Точка вне подготовленного дорожного графа')
 options={'pedestrian':{'walking_speed':walking_speed}} if mode=='pedestrian' else {'auto':{'speed_types':['freeflow','constrained']}}
 response=graph_request(graph,'isochrone',{'locations':[{**center,'radius':50,'search_cutoff':100}],'costing':mode,'costing_options':options,'contours':[{'time':minutes}],'polygons':True,'denoise':0,'generalize':0,'show_locations':True})
 features=response.get('features')
 if not isinstance(features,list):raise AdapterError('schema_changed','Нет массива изохроны')
 polygons=[f for f in features if f.get('geometry',{}).get('type') in ('Polygon','MultiPolygon')]
 snaps=[f for f in features if f.get('properties',{}).get('type')=='snapped']
 if len(polygons)!=1 or len(snaps)!=1:raise AdapterError('schema_changed','Нет одной изохроны и фактической привязки к графу')
 geometry=shape(polygons[0]['geometry'])
 if geometry.geom_type not in ('Polygon','MultiPolygon') or not geometry.is_valid or geometry.is_empty or geometry.has_z:raise AdapterError('schema_changed','Некорректная геометрия изохроны')
 if polygons[0]['properties'].get('contour')!=minutes:raise AdapterError('schema_changed','Неверный интервал изохроны')
 coordinates=snaps[0]['geometry'].get('coordinates')
 if snaps[0]['geometry'].get('type')!='MultiPoint' or not coordinates:raise AdapterError('schema_changed','Некорректная привязка к графу')
 from pyproj import Geod
 distances=[]
 for coordinate in coordinates:
  if len(coordinate)!=2 or not (-180<=coordinate[0]<=180 and -90<=coordinate[1]<=90):raise AdapterError('schema_changed','Некорректные координаты привязки')
  distances.append(abs(Geod(ellps='WGS84').inv(center['lon'],center['lat'],*coordinate)[2]))
 if max(distances)>100.5:raise AdapterError('routing_unavailable','Привязка к графу дальше допустимых 100 м; уточните вход')
 from .geoanalysis import projected
 crs=graph.get('metric_crs',32637)
 conservative=projected(coverage,crs).buffer(-200)
 partial=not conservative.covers(projected(geometry,crs))
 return geometry,{'mode':mode,'minutes':minutes,'walking_speed_kmh':walking_speed if mode=='pedestrian' else None,'speed_model':'walking speed with graph access/penalties' if mode=='pedestrian' else 'Valhalla static freeflow/constrained; no current or predicted traffic','graph_id':graph['id'],'graph_boundary_partial':partial,'graph_buffer_margin_m':200,'input_origin':center,'snapped_coordinates':coordinates,'snap_distances_m':[round(d,2) for d in distances],'snap_max_distance_m':round(max(distances),2),'snap_search_cutoff_m':100,'snap_notice':'Привязка выбирает доступные рёбра графа; проверьте сторону улицы и барьеры, если вход расположен рядом с ними.'}
