from .categories import Category
"""Versioned, project-scoped context and research inputs; missing data stays missing."""
import csv,hashlib,io,json,math,os
from datetime import datetime,timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4
from fastapi import APIRouter,UploadFile,File,Form,HTTPException,Query
from fastapi.responses import Response
from pydantic import BaseModel,Field,ConfigDict
from sqlalchemy import select
from shapely.geometry import shape,Point,mapping,box
from pyproj import Transformer
from .config import settings
from .db import Session,transaction
from . import models as m
from .research import normalize_footfall,parse_gtfs_zip,gtfs_departures,gtfs_direct_journeys,huff_shares,forecast_revenue
from .imports import read_table,safe_csv

router=APIRouter(prefix='/api/research',tags=['Research and context'])
KINDS={'footfall','construction','demography','sales','gtfs'}
HEADERS={'footfall':['observation_id','source','start','end','lon','lat','count','method'],
 'construction':['key','name','lon','lat','status','planned_flats','commissioning_date','source','source_url','observed_at','coordinate_source'],
 'demography':['key','name','value','unit','period','territorial_level','territory_code','territory_name','source','source_url'],
 'sales':['location_id','month','sales']}

def project(pid):
 with Session() as session:
  p=session.get(m.Project,pid)
  if not p:raise HTTPException(404,'Проект не найден')
  return p

def folder(pid):
 from .shared_storage import directory
 root=directory(settings.data_dir/'prepared'/'research')
 return directory(root/project(pid).id)

def versions(pid,kind=None,with_data=True):
 root=folder(pid)
 result=[]
 for path in root.glob('*/*.json'):
  if path.name.endswith('.meta.json') or (kind and path.parent.name!=kind):continue
  meta=path.with_suffix('.meta.json')
  if not with_data and meta.is_file():row=json.loads(meta.read_text(encoding='utf-8'))
  else:row=json.loads(path.read_text(encoding='utf-8'))
  result.append(row)
 return sorted(result,key=lambda r:r['created_at'],reverse=True)


def latest(pid,kind):
 rows=versions(pid,kind,False)
 return json.loads((folder(pid)/kind/(rows[0]['id']+'.json')).read_text(encoding='utf-8')) if rows else None

def current_gtfs(pid,today=None):
 """Return the newest GTFS version whose service period contains today."""
 from datetime import date
 day=today or date.today()
 for row in versions(pid,'gtfs'):
  data=row.get('data',{})
  try:
   if data.get('feed_start') and data.get('feed_end') and date.fromisoformat(data['feed_start'])<=day<=date.fromisoformat(data['feed_end']):
    return row
  except (TypeError,ValueError):
   continue
 return None

def save(pid,kind,data,source,url=None):
 project(pid)
 from urllib.parse import urlparse
 if url:
  parsed=urlparse(url)
  if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password:raise ValueError('Нужна HTTP(S) ссылка на источник без пароля')
 payload={'kind':kind,'data':data,'source':source,'source_url':url}
 ident=hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
 target=folder(pid)/kind/(ident+'.json')
 from .shared_storage import directory
 directory(target.parent)
 payload.update(id=ident,project_id=pid,created_at=datetime.now(timezone.utc).isoformat())
 # Same lock as backup; one atomic file version, previous inputs remain intact.
 with transaction() as session:
  session.execute(__import__('sqlalchemy').text('SELECT pg_advisory_xact_lock(1001)'))
  if target.exists():return {**json.loads(target.read_text(encoding='utf-8')),'reused':True}
  temp=target.with_suffix('.'+uuid4().hex+'.pending')
  temp.write_text(json.dumps(payload,ensure_ascii=False,allow_nan=False),encoding='utf-8');os.replace(temp,target)
  metadata=target.with_suffix('.meta.json');pending=metadata.with_suffix('.pending');pending.write_text(json.dumps(summary(payload),ensure_ascii=False),encoding='utf-8');os.replace(pending,metadata)
 return {**payload,'reused':False}

def summary(row):
 if 'data' not in row:return row
 data=row['data'];return {k:v for k,v in row.items() if k!='data'}|{'records':len(data) if isinstance(data,list) else len(data.get('stops',{})),'metadata':{'feed_start':data.get('feed_start'),'feed_end':data.get('feed_end'),'timezone':data.get('timezone')} if isinstance(data,dict) else None}

def prepared_context(pid):
 p=project(pid);rows=[];city=p.city.casefold();center=shape(p.territory_geojson).representative_point()
 for path in sorted((settings.data_dir/'prepared').glob('context-*.json')):
  value=json.loads(path.read_text(encoding='utf-8'))
  region=value.get('region','')
  matches=(box(39.45,47.10,40.0,47.45).covers(center) and region=='Rostov') or (box(37.2,55.5,37.9,56.0).covers(center) and any(x in city for x in ('моск','московск')) and region=='Moscow')
  if not matches:continue
  rows.append(value)
 return rows

@router.get('/datasets')
def datasets(project_id:str):
 rows=versions(project_id,with_data=False);seen=set();result=[]
 for row in rows:
  active=row['kind'] not in seen;seen.add(row['kind']);result.append(summary(row)|{'active':active})
 dem=latest(project_id,'demography');return {'versions':result,'imported_demography':dem['data'] if dem else [],'prepared_context':prepared_context(project_id),'note':'Версии сохраняются; отсутствие входов не заменяется нулём.'}

@router.get('/templates/{kind}')
def template(kind:str):
 if kind not in HEADERS:raise HTTPException(404,'Для расписаний загрузите GTFS ZIP')
 output=io.StringIO();csv.writer(output).writerow(HEADERS[kind])
 return Response(output.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="{kind}.csv"'})

def numeric(value,label,minimum=0):
 try:v=float(value.replace(' ','').replace('\u00a0','').replace('\u202f','').replace(',','.')) if isinstance(value,str) else float(value)
 except (TypeError,ValueError):raise ValueError(label+': нужно число')
 if not math.isfinite(v) or v<minimum:raise ValueError(label+': недопустимое число')
 return v

def normalized_rows(kind,rows,p):
 if not isinstance(rows,list) or len(rows)>10000 or any(not isinstance(r,dict) for r in rows):raise ValueError('Ожидается список, максимум 10000 строк')
 territory=shape(p.territory_geojson)
 from urllib.parse import urlparse
 for row in rows:
  url=row.get('source_url')
  if url:
   parsed=urlparse(str(url))
   if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password:raise ValueError('Некорректная ссылка на источник')
 if kind=='footfall':rows=normalize_footfall(rows,max_rows=10000)
 elif kind=='sales':
  seen=set()
  for row in rows:
   identity=(str(row.get('location_id','')),str(row.get('month','')))
   if identity in seen:raise ValueError('Повтор location_id/month: одна агрегированная сумма за месяц')
   seen.add(identity);row['sales']=numeric(row.get('sales'),'Продажи')
  forecast_revenue(rows)
 elif kind=='demography':
  for row in rows:
   if any(not row.get(k) for k in ('name','unit','period','territorial_level','territory_code','territory_name','source')):raise ValueError('Нужны показатель, единица, период, уровень, код/название территории и источник')
   row['value']=numeric(row.get('value'),'Показатель')
 elif kind=='construction':
  for row in rows:
   if any(not row.get(k) for k in ('key','name','status','source','observed_at','coordinate_source')):raise ValueError('Нужны ключ, название, статус, источник, дата и происхождение координат')
   datetime.fromisoformat(str(row['observed_at']).replace('Z','+00:00'))
   row['planned_flats']=numeric(row['planned_flats'],'Квартиры') if row.get('planned_flats') not in (None,'') else None
   row['commissioning_date']=row.get('commissioning_date') or None
 if kind in ('construction','footfall'):
  for row in rows:
   row['lon']=numeric(row.get('lon'),'Долгота',-180);row['lat']=numeric(row.get('lat'),'Широта',-90)
   if row['lon']>180 or row['lat']>90 or not territory.covers(Point(row['lon'],row['lat'])):raise ValueError('Точка вне проекта; импортируйте данные выбранной территории')
 return rows

@router.post('/import')
async def import_data(project_id:str,kind:Literal['footfall','construction','demography','sales','gtfs']=Form(...),source:str=Form(...,max_length=200),source_url:str|None=Form(None,max_length=2000),file:UploadFile=File(...)):
 p=project(project_id);limit=30*1024*1024 if kind=='gtfs' else 10*1024*1024;body=await file.read(limit+1)
 if len(body)>limit:raise HTTPException(413,'Файл превышает лимит')
 try:
  if kind=='gtfs':data=parse_gtfs_zip(body)
  else:
   suffix=Path(file.filename or '').suffix.lower()
   if suffix=='.json':
    rows=json.loads(body);rows=rows.get('rows',rows.get('offers',[])) if isinstance(rows,dict) else rows
   else:_,rows=read_table(body,suffix)
   data=normalized_rows(kind,rows,p)
  row=save(project_id,kind,data,source.strip() or 'Пользовательский импорт',source_url)
  return summary(row)
 except (ValueError,TypeError,KeyError,json.JSONDecodeError) as e:raise HTTPException(400,str(e)) from e

@router.get('/map')
def map_layers(project_id:str):
 p=project(project_id);territory=shape(p.territory_geojson);result={}
 for kind in ('construction','footfall'):
  imported=latest(project_id,kind);records=list(imported['data']) if imported else []
  if kind=='construction':records+=list((latest(project_id,'construction_public') or {}).get('data',[]))
  records+= [r for context in prepared_context(project_id) if context['kind']==kind for r in context['rows']]
  features=[];seen=set()
  for r in records:
   if r.get('lon') is None or r.get('lat') is None:continue
   point=Point(float(r['lon']),float(r['lat']));key=(r.get('source'),r.get('key',r.get('observation_id')))
   if key in seen or not territory.covers(point):continue
   seen.add(key);features.append({'type':'Feature','geometry':mapping(point),'properties':r})
  result[kind]={'type':'FeatureCollection','features':features,'status':'available' if features else 'no_data'}
 return result

class Strict(BaseModel):model_config=ConfigDict(extra='forbid')
class PointRequest(Strict):
 project_id:str;candidate_id:str
class FootfallInput(PointRequest):
 start:str;end:str;count:int=Field(ge=0);method:str=Field(min_length=2,max_length=200)
@router.post('/footfall')
def add_footfall(values:FootfallInput):
 p=project(values.project_id)
 with Session() as session:
  c=session.get(m.Candidate,values.candidate_id)
  if not c or c.project_id!=p.id:raise HTTPException(404,'Локация не найдена')
  rows=latest(p.id,'footfall');rows=rows['data'] if rows else []
  record={'observation_id':uuid4().hex,'source':'Собственный замер','start':values.start,'end':values.end,'count':values.count,'method':values.method,'lon':c.lon,'lat':c.lat,'name':c.name}
 return summary(save(p.id,'footfall',normalize_footfall(rows+[record]),'Собственные замеры'))

class TransitInput(PointRequest):
 date:str;time:str='09:00';radius_m:int=Field(default=500,ge=50,le=2000);destination_id:str|None=None
 road_access:bool=True;transfer_buffer_seconds:int=Field(default=120,ge=60,le=1800)
@router.post('/transit')
def transit(values:TransitInput):
 p=project(values.project_id)
 from datetime import date
 day=date.fromisoformat(values.date);row=current_gtfs(p.id,day)
 if row is None:return {'status':'no_data','reason':'Для этой территории не найдено проверенного действующего расписания. Источники проверяются автоматически; остановки OSM не содержат времени рейсов.'}
 with Session() as session:
  c=session.get(m.Candidate,values.candidate_id)
  if not c or c.project_id!=p.id:raise HTTPException(404,'Локация не найдена')
  from .transit_paths import walking_access,straight_access,timetable_options
  from .adapters import AdapterError
  from .routing import graph_manifest
  graph=graph_manifest(p.id) if values.road_access else None
  if values.road_access and not graph:return {'status':'routing_unavailable','reason':'Для пешего подхода нужен граф этого города. Проверьте «Настройки» либо явно выберите подход по прямой.'}
  try:
   if values.road_access:origins,access_quality=walking_access(row['data'],(c.lon,c.lat),values.radius_m,graph)
   else:origins=straight_access(row['data'],(c.lon,c.lat),values.radius_m);access_quality={'method':'straight_line_model','truncated':False,'walking_speed_kmh':5}
   destinations=None
   if values.destination_id:
    dest=session.get(m.Candidate,values.destination_id)
    if not dest or dest.project_id!=p.id:raise HTTPException(404,'Конечная локация не найдена')
    if values.road_access:destinations,egress_quality=walking_access(row['data'],(dest.lon,dest.lat),values.radius_m,graph,reverse=True)
    else:destinations=straight_access(row['data'],(dest.lon,dest.lat),values.radius_m);egress_quality={'method':'straight_line_model','truncated':False}
   options=timetable_options(row['data'],values.date,values.time,origins,destinations,transfer_buffer=values.transfer_buffer_seconds)
  except AdapterError:return {'status':'routing_unavailable','reason':'Дорожный движок не ответил. Подход по прямой автоматически не подставляется; проверьте граф или выберите этот режим явно.'}
  data={'status':'available','dataset':summary(row),**options,'access':access_quality,'method':'Расписание GTFS; пеший подход по дорожной сети.' if values.road_access else 'Расписание GTFS; время подхода моделируется по прямой со скоростью 5 км/ч.','note':'Максимум одна пересадка на том же ID остановки, до 3 часов поиска. Время запаса на пересадку — предположение модели, не измеренная гарантия. Realtime и переходы между разными остановками не учитываются.'}
  if values.destination_id:data['egress']=egress_quality
 return data

class DemandInput(Strict):
 project_id:str;candidates:list[dict]=Field(max_length=100);beta:float=Field(default=1,ge=0,le=10);outside_attractiveness:float=Field(default=1,gt=0);budget:float|None=Field(default=None,ge=0)
@router.post('/demand')
def demand(values:DemandInput):
 p=project(values.project_id)
 with Session() as session:
  allowed={c.id for c in session.scalars(select(m.Candidate).where(m.Candidate.properties['deleted_at'].astext.is_(None),m.Candidate.project_id==p.id))}
 if any(str(r.get('id')) not in allowed for r in values.candidates):raise ValueError('Выберите локации текущего проекта')
 result=huff_shares(values.candidates,values.beta,outside_attractiveness=values.outside_attractiveness,budget=values.budget)
 sensitivity=[{'beta':beta,'result':huff_shares(values.candidates,beta,outside_attractiveness=values.outside_attractiveness)} for beta in sorted({max(0,values.beta-.5),values.beta,values.beta+.5})]
 saved=save(p.id,'demand',{'input':values.model_dump(),'result':result,'sensitivity':sensitivity},'Пользовательский сценарий')
 return {'result':result,'sensitivity':sensitivity,'snapshot_id':saved['id'],'note':'Параметры заданы пользователем. Это сценарные доли, не проверенный прогноз выручки.'}

@router.post('/forecast')
def forecast(project_id:str):
 row=latest(project_id,'sales')
 if row is None:return {'status':'no_data','reason':'Нужна агрегированная история продаж минимум по 3 точкам за 12 месяцев. Новая точка вне области модели.'}
 result=forecast_revenue(row['data']);saved=save(project_id,'forecast',{'input_dataset':row['id'],'result':result},'Проверка истории продаж')
 return {**result,'snapshot_id':saved['id'],'input_dataset':row['id']}

class SearchInput(Strict):
 project_id:str;business_category:Category=Category.PICKUP_POINT;population_dataset_id:str;limit:int=Field(default=20,ge=1,le=50);radius_m:int=Field(default=500,ge=100,le=2000)
@router.post('/search')
def search(values:SearchInput):
 from .mvp_routes import overlays,catalogue
 p=project(values.project_id);population=overlays(p.id,values.population_dataset_id)['population']
 if population.get('status')!='available':return {'status':'no_data','reason':'Нет населения в выбранной зоне'}
 # Grid screening only; exact candidate analyses stay on existing radius/routing jobs.
 pois=catalogue(p.id,business_category=values.business_category,brands=None,category=None,source=None,search=None,max_age_days=None,status=None,marked=False,lon=None,lat=None,radius_m=None)['features']
 tr=Transformer.from_crs(4326,p.analysis_crs,always_xy=True)
 import numpy as np
 xy=np.array([tr.transform(*f['geometry']['coordinates']) for f in pois]).reshape(-1,2)
 cells=population['features'];results=[]
 for f in cells[:2000]:
  point=shape(f['geometry']).representative_point();x,y=tr.transform(point.x,point.y)
  count=int(np.sum(np.sum((xy-[x,y])**2,axis=1)<=values.radius_m**2)) if len(xy) else 0
  props=f['properties'];people=float(props.get('people',0));score=people/(1+count)
  if props.get('valid_area_m2',0)<=0:continue
  results.append({'lon':point.x,'lat':point.y,'people_model':people,'competitors':count,'screening_score':score,'population_year':props.get('year'),'geometry':f['geometry'],'valid_area_m2':props.get('valid_area_m2')})
 results.sort(key=lambda r:r['screening_score'],reverse=True)
 row=save(p.id,'search',{'input':values.model_dump(),'rows':results[:values.limit],'method':'Население ячейки 500 м / (1 + конкуренты в радиусе); предварительный отбор, не спрос и не помещение.'},'Предварительный отбор территорий')
 return {'status':'available','rows':results[:values.limit],'evaluated':len(results),'snapshot_id':row['id'],'method':row['data']['method'],'population_year':population.get('year'),'poi_completeness':'unknown'}

@router.get('/quality')
def quality(project_id:str):
 from .mvp_routes import catalogue,offer_feed
 p=project(project_id)
 data=catalogue(p.id,business_category=None,brands=None,category=None,source=None,search=None,max_age_days=None,status=None,marked=False,lon=None,lat=None,radius_m=None)
 records=[f['properties'] for f in data['features']];offer=offer_feed(p.id,deal_type=None,property_type=None,min_area=None,max_area=None,max_price=None,min_samples=3)
 suggestions=[]
 points=offer['offers'];tr=Transformer.from_crs(4326,p.analysis_crs,always_xy=True)
 for i,a in enumerate(points):
  ax,ay=tr.transform(a['lon'],a['lat'])
  for b in points[i+1:]:
   if a['source']==b['source'] or a['deal_type']!=b['deal_type'] or a.get('property_type')!=b.get('property_type'):continue
   bx,by=tr.transform(b['lon'],b['lat'])
   if (ax-bx)**2+(ay-by)**2<=20**2 and abs(a['area_m2']-b['area_m2'])<=max(1,a['area_m2']*.02):
    suggestions.append({'first':{'source':a['source'],'offer_key':a['offer_key']},'second':{'source':b['source'],'offer_key':b['offer_key']},'reason':'Близкие координаты, одинаковые сделка/тип и площадь. Совпадение не подтверждено; предложения сохранены отдельно.'})
    if len(suggestions)>=50:break
  if len(suggestions)>=50:break
 return {'records':len(records),'missing_address':sum(not r.get('address') for r in records),'missing_date':sum(not r.get('observed_at') for r in records),'poi_quality':data['quality'],'offers':{'located_in_project':len(offer['offers']),'unresolved':offer['unresolved_count'],'connected_count':offer.get('connected_count',0),'source_count':offer['source_count'],'unknown_rent_period':sum(r.get('price_status')=='unknown_period' for r in points),'possible_duplicate_offers':suggestions},'note':'Полнота реального мира неизвестна; адреса и входы без подтверждения не восстанавливаются предположением.'}

@router.get('/datasets/{dataset_id}/export')
def export_dataset(dataset_id:str,project_id:str):
    import re
    if not re.fullmatch('[0-9a-f]{64}',dataset_id):raise HTTPException(404,'Версия не найдена')
    matches=list(folder(project_id).glob('*/'+dataset_id+'.json'))
    if len(matches)!=1:raise HTTPException(404,'Версия этого проекта не найдена')
    return Response(matches[0].read_bytes(),media_type='application/json',headers={'Content-Disposition':f'attachment; filename="research-{dataset_id[:12]}.json"'})

class AutomaticDemandInput(Strict):
    project_id:str;population_dataset_id:str;business_category:Category=Category.PICKUP_POINT;radius_m:int=Field(default=2000,ge=500,le=5000)

@router.post('/demand/automatic')
def automatic_demand(values:AutomaticDemandInput):
    from .mvp_routes import overlays,catalogue
    p=project(values.project_id)
    with Session() as session:
        all_points=list(session.scalars(select(m.Candidate).where(m.Candidate.properties['deleted_at'].astext.is_(None),m.Candidate.project_id==p.id)))
    points=[c for c in all_points if c.kind!='own']
    own_points=[c for c in all_points if c.kind=='own']
    if not points:return {'status':'no_candidates','reason':'Добавьте локацию на карте.'}
    if len(points)>20:raise ValueError('Автоматический сценарий ограничен 20 кандидатами')
    population=overlays(p.id,values.population_dataset_id)['population']
    if population.get('status')!='available':return {'status':'no_data','reason':'Нет слоя населения выбранной территории'}
    pois=catalogue(p.id,business_category=values.business_category,brands=None,category=None,source=None,search=None,max_age_days=None,status=None,marked=False,lon=None,lat=None,radius_m=None)['features']
    linked={(c.properties or {}).get('linked_place_id') for c in all_points} - {None}
    locations=[{'id':c.id,'lon':c.lon,'lat':c.lat,'kind':'candidate','name':c.name} for c in points]
    locations += [{'id':'own:'+c.id,'lon':c.lon,'lat':c.lat,'kind':'own','name':c.name} for c in own_points]
    locations += [{'id':'poi:'+str(f['properties']['id']),'lon':f['geometry']['coordinates'][0],'lat':f['geometry']['coordinates'][1],'kind':'competitor','name':f['properties'].get('name')} for f in pois if f['properties']['id'] not in linked]
    tr=Transformer.from_crs(4326,p.analysis_crs,always_xy=True)
    import numpy as np
    xy=np.array([tr.transform(r['lon'],r['lat']) for r in locations]);allocated=np.zeros(len(locations));outside=0.;people_total=0.;observed_cells=0
    for cell in population['features'][:2000]:
        people=float(cell['properties'].get('people',0));center=shape(cell['geometry']).representative_point();x,y=tr.transform(center.x,center.y)
        distances=np.sqrt(np.sum((xy-[x,y])**2,axis=1));weights=np.where(distances<=values.radius_m,1/np.maximum(distances/1000,.05),0)
        denominator=1+float(weights.sum());allocated+=people*weights/denominator;outside+=people/denominator;people_total+=people;observed_cells+=1
    rows=[{**r,'allocated_residents_model':float(allocated[i]),'share_of_study_population':float(allocated[i]/people_total) if people_total else None} for i,r in enumerate(locations) if r['kind']=='candidate']
    competitor_total=float(sum(allocated[i] for i,r in enumerate(locations) if r['kind']=='competitor'))
    result={'status':'scenario','candidates':rows,'competitors':sum(r['kind']=='competitor' for r in locations),'own_network_count':len(own_points),'own_network_residents_model':float(sum(allocated[i] for i,r in enumerate(locations) if r['kind']=='own')),'population_year':population.get('year'),'population_total':people_total,'outside_residents_model':outside,'competitor_residents_model':competitor_total,'conservation_error':abs(people_total-(float(allocated.sum())+outside)),'cells':observed_cells,'radius_m':values.radius_m,'method':'Равная привлекательность; расстояние по прямой в км, минимум 50 м; beta=1; внешняя альтернатива с весом 1 (эквивалент точки в 1 км). Население распределяется между кандидатами, наблюдаемыми конкурентами и внешней альтернативой.','note':'Автоматический сценарий потенциального охвата жителей. Это не реальные покупатели, не продажи и не рублёвый прогноз. Каталог конкурентов имеет неизвестную полноту.'}
    saved=save(p.id,'automatic_demand',{'input':values.model_dump(),'result':result},'OSM + GHSL; автоматический сценарий')
    return {**result,'snapshot_id':saved['id']}
