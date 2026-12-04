import json
from functools import lru_cache
from pathlib import Path
from pyproj import Transformer
from shapely.geometry import shape, mapping, Point, Polygon, MultiPolygon
from shapely import transform

@lru_cache
def russia():
    return shape(json.loads((Path(__file__).parent/'assets/russia.geojson').read_text(encoding='utf-8'))['geometry'])

def validate_geometry(geometry: dict):
    if len(json.dumps(geometry))>1024*1024: raise ValueError('Контур превышает ограничение 1 МБ')
    try: result = shape(geometry)
    except (ValueError,KeyError,TypeError) as error: raise ValueError('Некорректный GeoJSON полигона') from error
    if result.geom_type not in ('Polygon','MultiPolygon') or not result.is_valid or result.is_empty or result.has_z:
        raise ValueError('Нужен корректный полигон без самопересечения')
    if not russia().covers(result):
        raise ValueError('Территория выходит за российский контур Natural Earth; уточните границу')
    return result

def multi(geometry):
    return geometry if geometry.geom_type=='MultiPolygon' else MultiPolygon([geometry])

def check_point(lon, lat, territory):
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError('Недопустимые координаты; порядок: долгота, широта')
    if not shape(territory).covers(Point(lon,lat)):
        swapped = shape(territory).covers(Point(lat,lon)) if abs(lon)<=90 else False
        raise ValueError('Координаты переставлены; подтвердите исправление' if swapped else 'Точка вне территории проекта')

def projected(geometry, crs):
    return transform(geometry, Transformer.from_crs(4326, crs, always_xy=True).transform, interleaved=False)

def radius_zone(lon, lat, meters, crs):
    point = projected(Point(lon,lat),crs)
    return transform(point.buffer(meters,quad_segs=64), Transformer.from_crs(crs,4326,always_xy=True).transform, interleaved=False)

def validate_crs(crs: int, geometry):
    from pyproj import CRS
    from pyproj.exceptions import CRSError
    try: spec=CRS.from_epsg(crs)
    except CRSError as error: raise ValueError('Неизвестный расчётный EPSG CRS') from error
    if not spec.is_projected or crs==3857 or any(x.unit_name!='metre' for x in spec.axis_info):
        raise ValueError('Для расчёта нужен метрический CRS территории, не Web Mercator')
    west,south,east,north=spec.area_of_use.bounds
    gx0,gy0,gx1,gy1=geometry.bounds
    if not (west<=gx0<=gx1<=east and south<=gy0<=gy1<=north):
        raise ValueError('Расчётный CRS не соответствует территории')
    return crs

def feature(geometry, properties=None, feature_id=None):
    return {'type':'Feature','id':feature_id,'geometry':mapping(geometry),'properties':properties or {}}
