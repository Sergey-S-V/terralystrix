"""Public OSM housing, entrances and barriers; no invented building residents."""
import json
import math
from shapely.geometry import Point, Polygon, LineString, shape, mapping
from .geoanalysis import projected
from .automatic_sources import fresh, overpass
from .models import now

VERSION='local-environment/1'

def parse(body, territory, observed, epoch):
    payload=json.loads(body)
    if not isinstance(payload.get('elements'),list) or payload.get('remark'):raise ValueError('Неполный ответ OSM')
    rows=[]
    for r in payload['elements']:
        tags=r.get('tags',{}); coords=r.get('geometry',[])
        try:
            if coords:
                points=[(float(p['lon']),float(p['lat'])) for p in coords]
                if len(points)>=4 and points[0]==points[-1] and tags.get('building'):geometry=Polygon(points)
                elif len(points)>=2:geometry=LineString(points)
                else:continue
            else:
                p=r.get('center',r);geometry=Point(float(p['lon']),float(p['lat']))
            if not geometry.is_valid or geometry.is_empty or not geometry.intersects(territory):continue
            if not all(math.isfinite(x) for x in geometry.bounds):continue
            kind='building' if tags.get('building') else 'entrance' if tags.get('entrance') else 'barrier' if tags.get('barrier') or tags.get('railway') in ('rail','tram') or tags.get('waterway') else 'crossing'
            def integer(key):
                value=str(tags.get(key,''))
                return int(value) if value.isdigit() and 0<int(value)<100000 else None
            identity=str(r['type'])+'/'+str(r['id'])
            rows.append(dict(key='osm:'+identity,kind=kind,geometry=mapping(geometry),
                name=tags.get('name'),address=', '.join(tags[k] for k in ('addr:street','addr:housenumber') if tags.get(k)) or None,
                building_type=tags.get('building'),flats=integer('building:flats'),levels=integer('building:levels'),
                start_date=tags.get('start_date'),access=tags.get('access'),foot=tags.get('foot'),wheelchair=tags.get('wheelchair'),
                barrier=tags.get('barrier') or tags.get('railway') or tags.get('waterway'),entrance=tags.get('entrance'),
                source_url='https://www.openstreetmap.org/'+identity,observed_at=observed,data_epoch=epoch,
                source_updated_at=r.get('timestamp'),source='OpenStreetMap',
                qualification='Картографические характеристики; число проживающих, заселённость и проходимость не измерены.'))
        except (ValueError,TypeError,KeyError):continue
    return rows

def refresh(project):
    from .research_routes import latest,save
    from .config import settings
    from .evidence_storage import write_json
    old=latest(project.id,'local_environment');path=settings.data_dir/'prepared'/'research'/project.id/'environment-check.json'
    try:check=json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):check={}
    if check.get('version')==VERSION and check.get('revision')==project.revision and fresh(check,7 if check.get('status')=='available' else 1/24):return {**check,'reused':True}
    territory=shape(project.territory_geojson)
    if projected(territory,project.analysis_crs).area>100_000_000:return dict(status='unsupported_scope',note='Подробный вырез ограничен 100 км²')
    w,s,e,n=territory.bounds
    query=f'[out:json][timeout:25];(way[building]({s},{w},{n},{e});node[entrance]({s},{w},{n},{e});nwr[barrier]({s},{w},{n},{e});way[railway=rail]({s},{w},{n},{e});way[waterway]({s},{w},{n},{e});node[highway=crossing]({s},{w},{n},{e}););out geom meta;'
    result=dict(version=VERSION,revision=project.revision,observed_at=now().isoformat(),previous_version_preserved=True)
    try:
        body,meta=overpass(query,max_bytes=12*1024*1024,max_seconds=50)
        rows=parse(body,territory,meta['observed_at'],meta.get('data_epoch'))
        save(project.id,'local_environment',rows,'OpenStreetMap — дома, входы, барьеры',meta['url'])
        result.update(status='available' if rows else 'empty_observed',records=len(rows),
                      counts={k:sum(r['kind']==k for r in rows) for k in ('building','entrance','barrier','crossing')},manifest=meta)
    except Exception as error:result.update(status='unavailable',reason=str(error)[:250],retained_records=len((old or {}).get('data',[])))
    write_json(path,result)
    return result

def summarise(rows,catchment=None,crs=None):
    selected=[]
    for r in rows:
        try:
            if catchment is None or projected(shape(r['geometry']),crs).intersects(catchment):selected.append(r)
        except (ValueError,KeyError,TypeError):continue
    buildings=[r for r in selected if r['kind']=='building']
    residential=[r for r in buildings if r.get('building_type') in ('apartments','residential','house','detached','dormitory','terrace')]
    flats=[r['flats'] for r in residential if r.get('flats')]
    return dict(buildings=len(buildings),residential_buildings=len(residential),buildings_with_flats=len(flats),known_flats=sum(flats),
                entrances=sum(r['kind']=='entrance' for r in selected),barriers=sum(r['kind']=='barrier' for r in selected),
                crossings=sum(r['kind']=='crossing' for r in selected),sources=[r['source_url'] for r in residential[:5]],
                observed_at=max((r.get('observed_at','') for r in selected),default=None),
                note='Частичный OSM-каталог. Квартиры не переводятся в фактических жителей; барьеры не заменяют маршрутизацию.')
