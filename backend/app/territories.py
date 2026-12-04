"""Map drafts are validated without creating or altering a project."""
import math
from pyproj import Geod
from shapely.geometry import Polygon,shape,mapping
from shapely.ops import unary_union
from .geoanalysis import validate_geometry,validate_crs
from .schemas import ConfirmedCoordinate

def suggested_crs(geometry):
    point=geometry.representative_point()
    zone=max(1,min(60,math.floor((point.x+180)/6)+1))
    for code in (32600+zone,3576,6933):
        try:return validate_crs(code,geometry)
        except ValueError:pass
    raise ValueError('Для этой территории не найден подходящий расчётный CRS; выберите меньшую зону')

def draft_territory(values):
    geod=Geod(ellps='WGS84')
    if values.mode=='circle':
        if values.center is None:raise ValueError('Выберите центр зоны на карте')
        center=ConfirmedCoordinate.model_validate(values.center)
        # An ellipsoidal circle, independent of the map's Web Mercator projection.
        ring=[geod.fwd(center.lon,center.lat,i*360/256,values.radius_m)[:2] for i in range(256)]
        geometry=Polygon(ring)
        method='Круг по геодезическому расстоянию WGS84; радиус в метрах'
    else:
        if not values.polygons:raise ValueError('Завершите хотя бы один полигон на карте')
        if sum(len(str(p)) for p in values.polygons)>1024*1024:raise ValueError('Контуры превышают ограничение 1 МБ')
        polygons=[validate_geometry(p) for p in values.polygons]
        geometry=unary_union(polygons)
        method='Объединение нарисованных полигонов; пересечения учтены один раз'
    territory=mapping(geometry)
    geometry=validate_geometry(territory)
    return {'territory':territory,'analysis_crs':suggested_crs(geometry),
            'area_km2':abs(geod.geometry_area_perimeter(geometry)[0])/1e6,'method':method}
