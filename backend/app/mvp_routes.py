"""Project-scoped endpoints for the location and premises MVP."""
import csv, io, json, math, statistics
from pathlib import Path
from collections import Counter, defaultdict
from fastapi import APIRouter, HTTPException, Query, UploadFile, File
from sqlalchemy import select
from shapely import transform
from shapely.geometry import Point, box, mapping, shape
from pyproj import Transformer
from .config import settings
from .mvp import classify_poi, latest_offers, normalize_offer, scope_offers, offer_candidate_external_id
from .db import get_session, transaction
from . import models as m
from .catalogue import active_places_query, place_dict, apply_filter, usable_dataset_ids
from .categories import selection, matches, REGISTRY, SIGNATURE

router = APIRouter(prefix='/api', tags=['MVP scenario'])

def _session():
    from .db import Session
    return Session()

def _offers_payload(project=None):
    paths=[settings.data_dir/'prepared'/'rostov-offers.json',*sorted((settings.data_dir/'prepared'/'offers').glob('*.json'))]
    rows=[];feeds=[];city=(project.city if project else '').casefold();center=shape(project.territory_geojson).representative_point() if project else None
    for path in paths:
        if not path.is_file() or path.stat().st_size>10_000_000:continue
        try:payload=json.loads(path.read_text(encoding='utf-8'))
        except (ValueError,OSError):continue
        if isinstance(payload,list):payload={'offers':payload,'source':path.stem}
        feedcity=payload.get('manifest',{}).get('city',payload.get('city','rostov' if path.name=='rostov-offers.json' else None))
        if project and feedcity=='rostov' and not box(39.45,47.10,40.0,47.45).covers(center):continue
        if project and feedcity=='moskovsky' and not box(37.2,55.5,37.55,55.7).covers(center):continue
        offers=payload.get('offers',[])
        if not isinstance(offers,list):continue
        rows.extend(r for r in offers if isinstance(r,dict));feeds.append({'source':payload.get('source',path.stem),'observed_at':payload.get('observed_at'),'records':len(offers),'manifest':payload.get('manifest',{})})
    source_names=list(dict.fromkeys(str(f['source']) for f in feeds if f.get('source')))
    return {'offers':rows,'source':', '.join(source_names),'observed_at':max((f['observed_at'] for f in feeds if f['observed_at']),default=None),'feeds':feeds}

def _features(items): return {'type':'FeatureCollection','features':items}
def _feature(geometry,properties): return {'type':'Feature','geometry':mapping(geometry),'properties':properties}

def _project_places(session,project_id,territory,*,category=None,source=None,search=None,max_age_days=None,status=None,marked=False,lon=None,lat=None,radius_m=None,limit=10000):
    source_ids=[source] if source else None
    dataset_ids=usable_dataset_ids(session,project_id,source_ids)
    query=apply_filter(active_places_query(project_id,source_ids,dataset_ids),category=category,source=source,search=search,max_age_days=max_age_days,status=status,marked=marked,lon=lon,lat=lat,radius_m=radius_m).distinct()
    rows=session.scalars(query.limit(limit+1)).all();incomplete=len(rows)>limit;rows=rows[:limit]
    records=[];seen=set()
    for place in rows:
        if place.id in seen: continue
        seen.add(place.id);row=place_dict(place)
        if row.get('lon') is not None and row.get('lat') is not None and territory.covers(Point(float(row['lon']),float(row['lat']))) and matches(row,category): records.append(row)
    return records,incomplete

@router.get('/categories')
def category_registry():
    return {**REGISTRY,'signature':SIGNATURE}

@router.get('/mvp/catalogue')
def catalogue(project_id:str, business_category:str|None=None, brands:str|None=None,category:str|None=None,source:str|None=None,search:str|None=None,max_age_days:int|None=Query(None,ge=0),status:str|None=None,marked:bool=False,lon:float|None=None,lat:float|None=None,radius_m:float|None=Query(None,gt=0,le=20000),categories:str|None=None):
    selected=selection(categories if categories is not None else category)
    business_selected=selection(business_category)
    with _session() as session:
        project=session.get(m.Project,project_id)
        if not project: raise HTTPException(404,'Проект не найден')
        territory=shape(project.territory_geojson)
        records,incomplete=_project_places(session,project_id,territory,category=selected,source=source,search=search,max_age_days=max_age_days,status=status,marked=marked,lon=lon,lat=lat,radius_m=radius_m)
        overview,overview_incomplete=_project_places(session,project_id,territory)
        items=[]; cats=Counter(); brand_counts=Counter();broad_categories=Counter()
        for row in overview:
            tags=row.get('categories_raw') or row.get('rawtags') or {}
            classified=classify_poi(row.get('name',''),tags)
            cats.update(row['categories'])
            if classified['brand']: brand_counts[classified['brand']]+=1
            broad_categories.update(row.get('categories') or [])
        selected_brands={x.strip().casefold() for x in (brands or '').split(',') if x.strip()}
        for row in records:
            raw=row.get('categories_raw') or row.get('rawtags') or row.get('fields',{}).get('rawtags') or row.get('fields',{}).get('tags') or {}
            classified=classify_poi(row.get('name',''),raw)
            row['business_category']=classified['category'];row['brand']=classified['brand'];row['is_pickup']=classified['is_pickup']
            if not matches(row,business_selected): continue
            if selected_brands and (classified['is_pickup'] or not selected) and classified['brand'] not in selected_brands: continue
            items.append(_feature(Point(row['lon'],row['lat']),row))
        datasets=session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.id.in_(usable_dataset_ids(session,project_id)))).all()
        incomplete=incomplete or overview_incomplete
        return {'type':'FeatureCollection','features':items,'totals':{'records':len(overview),'filtered':len(items),'business_categories':dict(cats),'brands':dict(brand_counts),'categories':dict(broad_categories)},'quality':{'datasets':[{'id':d.id,'source_id':d.source_id,'created_at':d.created_at.isoformat(),'manifest':d.manifest} for d in datasets],'status':'incomplete' if incomplete else 'no_data' if not datasets else 'available_catalogue','incomplete':incomplete,'limit':10000,'real_world_completeness':'unknown','observation_dates':sorted({r.get('observed_at') for r in records if r.get('observed_at')})}}

@router.get('/mvp/navigation')
def navigation(project_id:str,q:str=Query(...,min_length=2,max_length=120)):
    with _session() as session:
        project=session.get(m.Project,project_id)
        if not project: raise HTTPException(404,'Проект не найден')
        roads=[]
        for path in sorted((settings.data_dir/'prepared').glob('*-navigation.json')):
            if path.stat().st_size>20_000_000:continue
            try:roads.extend(json.loads(path.read_text(encoding='utf-8')).get('features',[]))
            except (ValueError,OSError):continue
        territory=shape(project.territory_geojson);needle=q.casefold();results=[]
        for feature in roads:
            properties=feature.get('properties',{});name=str(properties.get('name',''))
            if needle not in name.casefold(): continue
            line=shape(feature['geometry'])
            if not line.intersects(territory): continue
            clipped=line.intersection(territory)
            if clipped.is_empty: continue
            point=clipped.interpolate(.5,normalized=True)
            if any(r['name'].casefold()==name.casefold() for r in results):continue
            results.append({'name':name,'lon':point.x,'lat':point.y,'source':properties.get('source'),'source_url':properties.get('source_url'),'coordinate_type':'road midpoint, not building entrance','geometry':mapping(clipped)})
        return {'results':results[:20],'source':'local prepared OSM road extract','status':'available' if results else 'no_match','note':'Положение указывает на линию улицы и не является адресом входа.'}

@router.get('/mvp/location-label')
def location_label(project_id:str,lon:float,lat:float):
    from .schemas import ConfirmedCoordinate
    from .geoanalysis import check_point,projected
    coordinate=ConfirmedCoordinate(lon=lon,lat=lat)
    with _session() as session:
        project=session.get(m.Project,project_id)
        if not project:raise HTTPException(404,'Проект не найден')
        check_point(lon,lat,project.territory_geojson)
        point=projected(Point(coordinate.lon,coordinate.lat),project.analysis_crs);nearest=None
        for path in sorted((settings.data_dir/'prepared').glob('*-navigation.json')):
            if path.stat().st_size>20_000_000:continue
            try:features=json.loads(path.read_text(encoding='utf-8')).get('features',[])
            except (OSError,ValueError):continue
            for f in features:
                name=f.get('properties',{}).get('name')
                if not name:continue
                try:distance=point.distance(projected(shape(f['geometry']),project.analysis_crs))
                except (ValueError,TypeError,KeyError):continue
                if distance<=100 and (nearest is None or distance<nearest['distance_m']):nearest={'name':str(name),'distance_m':distance}
        return {'name':nearest['name']+' · место на карте' if nearest else 'Место на карте','address':None,'street_reference':nearest,'precision':'map_point; street reference is not a building address'}

@router.get('/mvp/overlays')
def overlays(project_id:str,population_dataset_id:str|None=None):
    with _session() as session:
        project=session.get(m.Project,project_id)
        if not project: raise HTTPException(404,'Проект не найден')
        territory=shape(project.territory_geojson)
        poi_rows,poi_incomplete=_project_places(session,project_id,territory)
        points=[]
        for row in poi_rows:
            if row.get('lon') is None or row.get('lat') is None or not territory.covers(Point(float(row['lon']),float(row['lat']))): continue
            tags=row.get('categories_raw') or row.get('rawtags') or row.get('fields',{}).get('tags') or {}
            kind=classify_poi(row.get('name',''),tags).get('category')
            points.append({'lon':row['lon'],'lat':row['lat'],'category':kind or ((row.get('categories') or ['other'])[0])})
        potential=[]
        tr=Transformer.from_crs(4326,project.analysis_crs,always_xy=True); inv=Transformer.from_crs(project.analysis_crs,4326,always_xy=True)
        metric_territory=transform(territory,tr.transform,interleaved=False); groups=defaultdict(Counter)
        for p in points:
            x,y=tr.transform(p['lon'],p['lat']); groups[(math.floor(x/500),math.floor(y/500))][p['category']]+=1
        maxscore=max((sum(c.values()) for c in groups.values()),default=0)
        potential_incomplete=len(groups)>2000
        for (ix,iy),counts in sorted(groups.items(),key=lambda item:sum(item[1].values()),reverse=True)[:2000]:
            cell=box(ix*500,iy*500,(ix+1)*500,(iy+1)*500).intersection(metric_territory)
            if cell.is_empty: continue
            potential.append(_feature(transform(cell,inv.transform,interleaved=False).intersection(territory),{'index':round(100*sum(counts.values())/maxscore) if maxscore else 0,'poi_count':sum(counts.values()),'category_counts':dict(counts),'formula':'100 × eligible POI count / maximum in territory','source':'project active POI','metric':'modeled infrastructure opportunity index; not pedestrian flow'}))
        population={'type':'FeatureCollection','features':[],'source':None,'year':None,'status':'unavailable','note':'Выберите подготовленный слой населения; отсутствие данных не означает ноль.'}
        if population_dataset_id:
            from .population import load_dataset,statistics,projected_statistics
            import rasterio
            manifest,path=load_dataset(population_dataset_id)
            with rasterio.open(path) as ds:
                if ds.width*ds.height>500000: raise HTTPException(400,'Слой населения превышает лимит 500 000 пикселей; подготовьте меньший вырез')
                if ds.nodata!=manifest.get('nodata'):raise ValueError('NoData растра отличается от паспорта')
                summary=statistics(ds,territory,manifest['units'])
                to_raster=Transformer.from_crs(project.analysis_crs,ds.crs,always_xy=True)
                geo_to_raster=Transformer.from_crs(4326,ds.crs,always_xy=True)
                raster_to_geo=Transformer.from_crs(ds.crs,4326,always_xy=True)
                raster_territory=transform(territory,geo_to_raster.transform,interleaved=False).intersection(box(*ds.bounds))
                west,south,east,north=metric_territory.bounds
                x0,x1=math.floor(west/500),math.ceil(east/500)
                y0,y1=math.floor(south/500),math.ceil(north/500)
                if (x1-x0)*(y1-y0)>50000:raise HTTPException(400,'Слишком большая сетка населения; уменьшите рабочую зону')
                features=[];population_truncated=False
                for ix in range(x0,x1):
                    for iy in range(y0,y1):
                        # Partition in the source raster projection before clipping.
                        # Shared cell edges cannot assign a boundary pixel twice.
                        metric_cell=box(ix*500,iy*500,(ix+1)*500,(iy+1)*500)
                        cell=transform(metric_cell,to_raster.transform,interleaved=False).intersection(raster_territory)
                        if cell.is_empty or cell.area<=1e-6:continue
                        value=projected_statistics(ds,cell,manifest['units'])
                        if value['people'] is None:continue
                        if len(features)>=2000:population_truncated=True;break
                        geometry=transform(cell,raster_to_geo.transform,interleaved=False).intersection(territory)
                        if geometry.is_empty:continue
                        features.append(_feature(geometry,{'people':value['people'],'density_people_km2_valid_area':value['density_people_km2_valid_area'],'valid_area_m2':value['valid_area_m2'],'source':manifest['source'],'year':manifest['year'],'units':'people / km² valid covered area','method':value['method'],'grid_size_m':500}))
                    if population_truncated:break
                population={'type':'FeatureCollection','features':features,'source':manifest['source'],'year':manifest['year'],'status':'incomplete' if population_truncated else summary['status'],'summary':summary,'grid_truncated':population_truncated,'maximum_features':2000,'dataset_id':manifest['id'],'observed_at':manifest.get('observed_at'),'note':manifest.get('data_epoch_note')}
        return {'population':population,'potential':{'type':'FeatureCollection','features':potential,'source':'active project POI','status':'incomplete' if poi_incomplete or potential_incomplete else 'modeled' if potential else 'unavailable','metric':'Infrastructure opportunity index; not measured flow','count':len(potential),'poi_source_incomplete':poi_incomplete,'grid_truncated':potential_incomplete,'maximum_features':2000}}

def _project_offers(project_id,session):
    project=session.get(m.Project,project_id)
    if not project: raise HTTPException(404,'Проект не найден')
    payload=_offers_payload(project);rows=list(payload.get('offers',[]));payload['raw_count']=len(rows);unresolved=sum(1 for r in rows if r.get('lon') is None or r.get('lat') is None)
    # Legacy premises observations are read through their original payload and normalized by the same helper.
    for observation in session.scalars(select(m.PremisesObservation).where(m.PremisesObservation.project_id==project_id)):
        raw=observation.payload
        if isinstance(raw,dict):
            legacy=raw.get('offers') if isinstance(raw.get('offers'),list) else [raw]
            for i,item in enumerate(legacy):
                if isinstance(item,dict): rows.append({**item,'source':item.get('source',raw.get('source','legacy premises observation')),'offer_key':item.get('offer_key',item.get('external_id',f'{observation.id}-{i}'))})
    territory=shape(project.territory_geojson); result=[]
    normalized=[];invalid=0
    for raw in rows:
        try:normalized.append(normalize_offer(raw))
        except (KeyError,TypeError,ValueError):invalid+=1
    inventory=latest_offers(normalized)
    missing=[r for r in inventory if r.get('lon') is None or r.get('lat') is None]
    located=[r for r in inventory if r.get('lon') is not None and r.get('lat') is not None]
    payload['inventory']={'city_records':len(inventory),'mapped_city_records':len(located),'unlocated_city_records':len(missing),'invalid_records':invalid,
                          'outside_zone_records':sum(not territory.covers(Point(r['lon'],r['lat'])) for r in located),
                          'zone_area_km2':round(transform(territory,Transformer.from_crs(4326,project.analysis_crs,always_xy=True).transform,interleaved=False).area/1_000_000,2),
                          'source_count':len(payload.get('feeds',[])),'scope_note':'На карте показаны только объявления внутри сохранённой рабочей зоны. Счётчики города включают весь собранный каталог; полнота рынка неизвестна.'}
    payload['unlocated_offers']=[r for r in missing if str(r.get('availability','')).casefold() not in ('reported_unavailable','unavailable','closed')][:100]
    scoped,skipped=scope_offers(rows,territory)
    tr=Transformer.from_crs(4326,project.analysis_crs,always_xy=True)
    latest=latest_offers(scoped)
    unavailable={(r.get('source'),r.get('offer_key')) for r in latest if str(r.get('availability','')).casefold() in ('reported_unavailable','unavailable','closed')}
    payload['excluded_unavailable_count']=len(unavailable)
    payload['excluded_non_premises_count']=sum(r.get('property_type')=='land' for r in latest)
    from .mvp import offer_freshness
    payload['excluded_stale_count']=sum(offer_freshness(r)!='recent_observation' for r in latest)
    for row in latest:
        if row.get('property_type')=='land':continue
        if (row.get('source'),row.get('offer_key')) in unavailable: continue
        if offer_freshness(row)!='recent_observation':continue
        x,y=tr.transform(float(row['lon']),float(row['lat']))
        row['grid_id']=f'{math.floor(x/500)}:{math.floor(y/500)}';result.append(row)
    payload=dict(payload);payload['unresolved_count']=skipped;payload['connected_count']=len(result);payload['source_count']=len({str(r.get('source')) for r in latest if r.get('source')})
    return project,payload,result

@router.get('/mvp/offers')
def offer_feed(project_id:str,deal_type:str|None=None,property_type:str|None=None,min_area:float|None=Query(None,ge=0),max_area:float|None=Query(None,ge=0),max_price:float|None=Query(None,ge=0),min_samples:int=Query(3,ge=1,le=100)):
    with _session() as session:
        project,payload,rows=_project_offers(project_id,session)
        rows=[r for r in rows if (not deal_type or r['deal_type']==deal_type) and (not property_type or r.get('property_type')==property_type) and (min_area is None or r['area_m2']>=min_area) and (max_area is None or r['area_m2']<=max_area) and (max_price is None or (r.get('monthly_total_rub') if r['deal_type']=='rent' else r.get('sale_total_rub')) is not None and (r.get('monthly_total_rub') if r['deal_type']=='rent' else r.get('sale_total_rub'))<=max_price)]
        groups=defaultdict(list)
        for row in rows:
            if row['deal_type']=='rent' and row.get('monthly_total_rub') is None:continue
            groups[(row['deal_type'],row.get('property_type','unknown'),row['grid_id'])].append(row)
        tr=Transformer.from_crs(4326,project.analysis_crs,always_xy=True);inv=Transformer.from_crs(project.analysis_crs,4326,always_xy=True);territory=transform(shape(project.territory_geojson),tr.transform,interleaved=False);features=[];grid=[]
        for (deal,typ,gid),values in groups.items():
            ix,iy=map(int,gid.split(':'));cell=box(ix*500,iy*500,(ix+1)*500,(iy+1)*500).intersection(territory)
            vals=[v['price_m2_month'] if deal=='rent' else v['price_m2'] for v in values]
            median=statistics.median(vals) if len(vals)>=min_samples else None
            properties={'deal_type':deal,'property_type':typ,'sample_count':len(vals),'median_rub_m2':median,'unit':'RUB/m²/month' if deal=='rent' else 'RUB/m²','status':('sparse' if len(vals)<3 else 'available') if median is not None else 'sparse' if vals else 'no_data','source':', '.join(sorted({str(v.get('source')) for v in values})),'observed_at':max(v['observed_at'] for v in values),'oldest_observation':min(v['observed_at'] for v in values)}
            grid.append({**properties,'grid_id':gid})
            if not cell.is_empty: features.append(_feature(transform(cell,inv.transform,interleaved=False).intersection(shape(project.territory_geojson)),properties))
        return {'offers':rows,'grid':_features(features),'grid_summary':grid,'source':payload.get('source'),'observed_at':payload.get('observed_at'),'count':len(rows),'raw_count':payload.get('raw_count',len(rows)),'connected_count':payload.get('connected_count',len(rows)),'source_count':payload.get('source_count',len(rows)),'unresolved_count':payload.get('unresolved_count',0),'excluded_stale_count':payload.get('excluded_stale_count',0),'excluded_non_premises_count':payload.get('excluded_non_premises_count',0),'excluded_unavailable_count':payload.get('excluded_unavailable_count',0),'status':'available' if rows else 'no_data','minimum_samples':min_samples,'feeds':payload.get('feeds',[]),'inventory':payload.get('inventory',{}),'unlocated_offers':payload.get('unlocated_offers',[]),'note':'Цены аренды: RUB/м²/месяц; продажи: RUB/м². Объявления старше 30 дней и без даты исключены из текущей карты и медиан, сохраняются в архиве CSV. Наличие публикации не гарантирует доступность помещения.'}

@router.post('/mvp/offers/{offer_key}/candidate')
def offer_candidate(offer_key:str,project_id:str=Query(...),source:str|None=None):
    from .projects import save_candidate,candidate_dict
    with transaction() as session:
        project,_,rows=_project_offers(project_id,session); matches=[r for r in rows if r['offer_key']==offer_key and (source is None or r.get('source')==source)]
        if not matches: raise HTTPException(404,'Предложение не найдено в территории проекта')
        if len(matches)>1: raise HTTPException(409,'Ключ неоднозначен; укажите источник предложения')
        row=matches[0]
        price_note=(f"Продажа, {row.get('sale_total_rub')} RUB total; {row.get('price_m2')} RUB/m²" if row['deal_type']=='sale' else f"Аренда {row.get('monthly_total_rub')} RUB/month" if row.get('monthly_total_rub') is not None else f"Аренда: {row.get('price_rub')} RUB; период не указан в источнике")
        premises={'area_m2':row['area_m2'],'rent_rub':row.get('monthly_total_rub') if row['deal_type']=='rent' else None,'rent_unit':'total','rent_period':'month','source_url':row.get('source_url'),'notes':f"{row['deal_type']} · {row.get('property_type','тип не указан')} · {price_note} · источник {row.get('source')} · дата {row.get('observed_at')}"}
        values={'external_id':offer_candidate_external_id(str(row.get('source','')),str(offer_key)),'name':row.get('name') or row.get('address') or 'Помещение из предложения','address':row.get('address'),'lon':float(row['lon']),'lat':float(row['lat']),'kind':'candidate','coordinate_source':row.get('coordinate_source') or 'Источник объявления; точность не подтверждена','premises':premises,'notes':'Добавлено из каталога предложений'}
        candidate,created=save_candidate(session,project,values)
        result={'candidate':candidate_dict(session,candidate),'created':created,'offer_key':offer_key}
    from .preparation import ensure
    ensure(project_id,candidate.id)
    return result

@router.post('/mvp/offers/import')
async def import_offers(project_id:str=Query(...),file:UploadFile=File(...)):
    name=(file.filename or '').lower();body=await file.read(10_000_001)
    if len(body)>10_000_000: raise HTTPException(413,'Файл больше 10 МБ')
    try:
        if name.endswith('.json'): rows=json.loads(body)
        elif name.endswith('.csv'):
            rows=list(csv.DictReader(io.StringIO(body.decode('utf-8-sig'))))
        elif name.endswith('.xlsx'):
            import openpyxl
            wb=openpyxl.load_workbook(io.BytesIO(body),read_only=True,data_only=True);ws=wb.active;it=ws.iter_rows(values_only=True);headers=[str(x or '').strip() for x in next(it)];rows=[dict(zip(headers,r)) for r in it]
        else: raise HTTPException(400,'Поддерживаются JSON, CSV и XLSX')
        if isinstance(rows,dict): rows=rows.get('offers',[])
        if not isinstance(rows,list) or len(rows)>10000: raise HTTPException(400,'Ожидался список предложений, максимум 10 000 строк')
        normalized=[]
        for i,row in enumerate(rows):
            if not isinstance(row,dict): raise ValueError(f'Строка {i+1}: ожидался объект предложения')
            row=dict(row);row.setdefault('offer_key',row.get('external_id',f'import-{i}'));row.setdefault('source','user import')
            if row.get('lon') is None or row.get('lat') is None or str(row.get('lon')).strip()=='' or str(row.get('lat')).strip()=='': continue
            normalized.append(normalize_offer(row))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400,f'Некорректный файл предложений: {exc}') from exc
    with transaction() as session:
        project=session.get(m.Project,project_id)
        if not project: raise HTTPException(404,'Проект не найден')
        territory=shape(project.territory_geojson);normalized=[r for r in normalized if territory.covers(Point(float(r['lon']),float(r['lat'])))]
        # Keep import rows in a project-owned observation payload so future requests remain scoped.
        session.add(m.PremisesObservation(project_id=project_id,payload={'import_batch':True,'offers':normalized,'source':file.filename,'observed_at':None}))
    return {'accepted':len(normalized),'project_id':project_id,'source':file.filename}

@router.get('/mvp/offers/export')
def export_offers(project_id:str):
    from fastapi.responses import Response
    from .imports import safe_csv
    with _session() as session:
        project=session.get(m.Project,project_id)
        if not project:raise HTTPException(404,'Проект не найден')
        payload=_offers_payload(project);rows=[]
        for raw in payload['offers']:
            try:rows.append(normalize_offer(raw))
            except (ValueError,KeyError,TypeError):continue
        rows=latest_offers(rows)
    headers=['source','offer_key','name','address','lon','lat','coordinate_source','deal_type','property_type','area_m2','price_rub','price_unit','rent_period','price_status','monthly_total_rub','sale_total_rub','observed_at','availability','source_url']
    output=io.StringIO();writer=csv.writer(output);writer.writerow(headers)
    for row in rows:writer.writerow([safe_csv(row.get(k,'')) for k in headers])
    return Response(output.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="property-offers.csv"'})
