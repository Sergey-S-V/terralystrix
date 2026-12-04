from shapely.geometry import Point,Polygon,box,shape
from shapely.ops import unary_union
import pytest
from app.browser_sweeps import build_plan,SweepInput
from app.browser_jobs import CATEGORIES
from app.geoanalysis import projected

def test_sweep_prioritizes_all_categories_at_point_then_clipped_rest_without_holes():
    territory=Polygon(box(37.35,55.59,37.38,55.62).exterior.coords,[box(37.37,55.605,37.375,55.61).exterior.coords])
    point=(37.36,55.60)
    tasks=build_plan(territory,32637,point=point,cell_m=1000)
    first=tasks[:len(CATEGORIES)]
    assert [t['category'] for t in first]==list(CATEGORIES)
    assert all(t['order'][0]==0 and shape(t['scope']).covers(Point(*point)) for t in first)
    regions=[shape(t['scope']) for t in tasks if t['category']=='pickup_point']
    combined=unary_union(regions)
    assert projected(combined.symmetric_difference(territory),32637).area<0.02
    assert not combined.covers(Point(37.372,55.607))
    assert sum(projected(g,32637).area for g in regions)-projected(combined,32637).area<0.02
    orders=[t['order'] for t in tasks]
    assert orders==sorted(orders)

def test_sweep_without_point_round_robins_all_categories_per_cell():
    tasks=build_plan(box(37.35,55.59,37.38,55.62),32637,cell_m=1000)
    n=len(CATEGORIES)
    assert [t['category'] for t in tasks[:n]]==list(CATEGORIES)
    assert len({str(t['scope']) for t in tasks[:n]})==1
    assert tasks[0]['order'][0]==1

def test_sweep_rejects_foreign_priority_point_and_enforces_pacing_budget():
    with pytest.raises(ValueError,match='вне рабочей'):
        build_plan(box(37.35,55.59,37.38,55.62),32637,point=(37.5,55.8))
    with pytest.raises(ValueError):SweepInput(project_id='p',request_key='k',interval_seconds=1)
    with pytest.raises(ValueError):SweepInput(project_id='p',request_key='k',max_batches=10000)

def test_grid_handles_disjoint_zone_with_no_point():
    region=unary_union([box(37.35,55.59,37.36,55.60),box(37.38,55.61,37.39,55.62)])
    tasks=build_plan(region,32637,cell_m=1000,categories=['pickup_point'])
    assert projected(unary_union([shape(t['scope']) for t in tasks]).symmetric_difference(region),32637).area<0.02
