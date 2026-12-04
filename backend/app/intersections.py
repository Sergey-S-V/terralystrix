"""Symmetric intersections and unioned overlap, measured in the project metric CRS."""
import time
from itertools import combinations
from shapely.geometry import shape,mapping
from shapely.ops import unary_union
from shapely import transform
from pyproj import Transformer
from .geoanalysis import projected

ALGORITHM='zone-intersection-union/1'

def calculate(rows,crs,population=None,check_cancel=None):
    started=time.monotonic()
    zones={r['candidate']['id']:projected(shape(r['zone']),crs) for r in rows}
    restore=Transformer.from_crs(crs,4326,always_xy=True).transform
    def check():
        if time.monotonic()-started>120:raise ValueError('Пересечения превысили120 секунд; уменьшите зоны или число кандидатов')
        return not check_cancel or check_cancel()
    def measure(geometry):
        if not check():return None
        geo=mapping(transform(geometry,restore,interleaved=False))
        # A shared boundary has zero area: no people are assigned to it.
        stats=population(shape(geo),check) if population and geometry.area>1e-6 else None
        if population and geometry.area>1e-6 and stats is None:return None
        return {'area_m2':geometry.area,'geometry':geo,'population':stats,'empty_area':geometry.area<=1e-6}
    pairs=[]
    for (left,a),(right,b) in combinations(sorted(zones.items()),2):
        intersection=a.intersection(b);result=measure(intersection)
        if result is None:return None
        union_area=a.union(b).area
        pairs.append({'left_id':left,'right_id':right,**result,'fraction_of_left':intersection.area/a.area,'fraction_of_right':intersection.area/b.area,'fraction_of_union':intersection.area/union_area})
    overlaps=[]
    for identity,zone in sorted(zones.items()):
        others=unary_union([g for key,g in zones.items() if key!=identity])
        overlap=zone.intersection(others);result=measure(overlap)
        if result is None:return None
        overlaps.append({'candidate_id':identity,**result,'fraction_of_candidate':overlap.area/zone.area,'note':'Intersection with union of all other zones; overlap counted once'})
    union=measure(unary_union(list(zones.values())))
    if union is None:return None
    return {'algorithm_version':ALGORITHM,'analysis_crs':crs,'units':{'area':'m²','fractions':'0–1'},'pairs':pairs,'overlap_with_other_zones':overlaps,'all_zones_union':union,'population_selected':bool(population),'meaning':'Spatial overlap of zones; not lost revenue or business cannibalization','population_note':'Population of valid covered pixels only; no extrapolation outside raster or through NoData'}
