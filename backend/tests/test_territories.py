import math
import pytest
from pyproj import Geod
from shapely.geometry import shape,box,mapping
from app.schemas import TerritoryDraftIn
from app.territories import draft_territory

def test_map_circle_uses_ellipsoidal_metres_and_city_crs():
    result=draft_territory(TerritoryDraftIn(mode='circle',center={'lon':82.921,'lat':55.03},radius_m=1000))
    polygon=shape(result['territory'])
    distances=[Geod(ellps='WGS84').inv(82.921,55.03,*p)[2] for p in polygon.exterior.coords]
    assert distances==pytest.approx([1000]*len(distances),abs=1e-5)
    assert result['analysis_crs']==32644
    assert result['area_km2']==pytest.approx(math.pi,rel=.001)

def test_overlapping_map_polygons_are_unioned_and_disjoint_preserved():
    left=box(37.6,55.76,37.62,55.78);right=box(37.61,55.76,37.63,55.78)
    far=box(37.64,55.76,37.65,55.77)
    result=draft_territory(TerritoryDraftIn(mode='polygons',polygons=[mapping(p) for p in (left,right,far)]))
    assert shape(result['territory']).equals(left.union(right).union(far))
    assert result['territory']['type']=='MultiPolygon'

def test_draft_never_accepts_foreign_or_invalid_area():
    with pytest.raises(ValueError,match='российский'):draft_territory(TerritoryDraftIn(mode='circle',center={'lon':2.35,'lat':48.85}))
    with pytest.raises(ValueError,match='Завершите'):draft_territory(TerritoryDraftIn(mode='polygons'))
    with pytest.raises(ValueError,match='самопересечения'):draft_territory(TerritoryDraftIn(mode='polygons',polygons=[{'type':'Polygon','coordinates':[[[37.61,55.76],[37.63,55.78],[37.61,55.78],[37.63,55.76],[37.61,55.76]]]}]))
