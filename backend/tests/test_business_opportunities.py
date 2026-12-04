from copy import deepcopy
from datetime import date
from pyproj import Transformer
from shapely.geometry import box,mapping
from shapely import transform
import pytest
from app.business_opportunities import calculate,finance,PROFILES,future_homes,digest


def fixture():
    inverse=Transformer.from_crs(32637,4326,always_xy=True)
    geo=lambda g:mapping(transform(g,inverse.transform,interleaved=False))
    cells=[box(x,y,x+500,y+500) for x in range(400000,403000,500) for y in range(5220000,5223000,500)]
    lon,lat=inverse.transform(401750,5221750)
    return dict(territory=geo(box(400000,5220000,403000,5223000)),crs=32637,today='2026-10-13',
        population={'features':[{'geometry':geo(c),'properties':{'people':1000,'valid_area_m2':250000}} for c in cells]},
        places=[dict(lon=lon+0.01,lat=lat,name='School',categories=['education'])],offers=[],construction=[],footfall=[],contexts=[])


def center(result):return result['cells'][21]['categories']['pickup_point']


def test_pvz_goods_turnover_is_not_owner_income():
    result=finance(PROFILES['pickup_point'],1000,2000,60000,45000,'base')
    assert result['gmv_rub']==2000000 and result['revenue_rub']==80000
    assert result['profit_rub']<0 and result['payback_months'] is None


def test_new_competitor_reduces_demand_and_distance_matters():
    data=fixture();baseline=center(calculate(data));lon,lat=calculate(data)['cells'][21]['lon'],calculate(data)['cells'][21]['lat']
    data['places'].append(dict(lon=lon,lat=lat,name='Ozon',categories=[],categories_raw={'shop':'parcel_pickup'}))
    nearby=center(calculate(data))
    data['places'][-1]['lon']+=.015
    distant=center(calculate(data))
    assert nearby['captured_customers']<distant['captured_customers']<baseline['captured_customers']


def test_population_mass_is_not_extrapolated_across_boundary():
    result=calculate(fixture());interior=center(result);edge=result['cells'][0]['categories']['pickup_point']
    assert 0<interior['residents']<=36000
    assert interior['coverage']>.99 and edge['coverage']<.6
    assert edge['residents']<interior['residents']


def test_cheaper_rent_improves_profit_without_changing_population():
    data=fixture();cell=calculate(data)['cells'][21]
    offer=dict(lon=cell['lon'],lat=cell['lat'],deal_type='rent',monthly_total_rub=90000,price_m2_month=1500,area_m2=60,property_type='retail',observed_at='2026-10-12')
    data['offers']=[offer];expensive=center(calculate(data))
    offer.update(monthly_total_rub=30000,price_m2_month=500);cheap=center(calculate(data))
    assert cheap['scenarios']['base']['profit_rub']>expensive['scenarios']['base']['profit_rub']
    assert cheap['residents']==expensive['residents']
    assert cheap['rent']['sample_count']==1 and not cheap['rent']['assumed']


def test_missing_inputs_are_not_zero_demand_or_success_probability():
    data=fixture();data['population']={};r=center(calculate(data))
    assert r['decision']=='insufficient' and r['score'] is None
    assert r['scenarios']['base']['profit_rub'] is None and r['probability_of_success'] is None
    assert r['residents'] is None
    assert r['rent']['assumed'] and r['gaps']


def test_scenarios_order_and_all_categories_available():
    for cell in calculate(fixture())['cells']:
        from app.categories import BY_ID
        assert set(cell['categories'])==set(BY_ID)
        for r in cell['categories'].values():
            if r['decision']=='insufficient':
                assert all(r['scenarios'][name]['profit_rub'] is None for name in ('low','base','high'))
            else:
                assert r['scenarios']['low']['profit_rub']<=r['scenarios']['base']['profit_rub']<=r['scenarios']['high']['profit_rub']


def test_no_synthetic_or_stale_construction():
    r=dict(key='b',planned_flats=100,commissioning_date='2027-01-01',observed_at='2026-10-12',source_url='https://example.org/building',lon=39.6,lat=47.2,status='planned')
    assert len(future_homes([r],date(2026,10,13)))==1
    for changes in ({'planned_flats':None},{'commissioning_date':None},{'observed_at':'2020-01-01'},{'status':'planned_secondary_source'},{'status':'commissioned'}):
        assert future_homes([{**r,**changes}],date(2026,10,13))==[]
    assert future_homes([r,{**r,'planned_flats':200}],date(2026,10,13))==[]


def test_digest_and_no_input_mutation():
    data=fixture();previous=deepcopy(data);calculate(data)
    assert data==previous and digest(data)==digest(previous)
    data['places'][0]['name']='Changed';assert digest(data)!=digest(previous)


def test_invalid_population_snapshot_uses_another_automatic_input(monkeypatch):
    from types import SimpleNamespace
    from app import business_routes as route,mvp_routes,population,auto_data,research_routes
    p=SimpleNamespace(id='p',city='Ростов-на-Дону',territory_geojson=mapping(box(39.6,47.18,39.65,47.22)),analysis_crs=32637)
    class Session:
        def __enter__(self):return self
        def __exit__(self,*args):pass
    monkeypatch.setattr(route,'Session',Session)
    monkeypatch.setattr(mvp_routes,'_project_places',lambda *a:([],False))
    monkeypatch.setattr(mvp_routes,'_project_offers',lambda *a:(p,{},[]))
    monkeypatch.setattr(population,'datasets',lambda:[{'id':'bad'},{'id':'good'}])
    monkeypatch.setattr(auto_data,'population_choice',lambda rows,*a:rows[0] if rows else None)
    def overlay(pid,ident):
        if ident=='bad':raise ValueError('SYNTHETIC corrupted checksum')
        return {'population':{'features':[{'geometry':p.territory_geojson,'properties':{'people':0,'valid_area_m2':250000}}],'status':'available'}}
    monkeypatch.setattr(mvp_routes,'overlays',overlay)
    monkeypatch.setattr(research_routes,'prepared_context',lambda *a:[])
    monkeypatch.setattr(research_routes,'latest',lambda *a:None)
    monkeypatch.setattr(research_routes,'current_gtfs',lambda *a:None)
    result=route.inputs(p)
    assert result['evidence']['population_dataset']['id']=='good'
    assert result['evidence']['population_checks'][0]['status']=='rejected'


def test_cancellation_stops_calculation_before_results():
    from app.business_routes import CalculationCancelled
    def cancelled(*args):raise CalculationCancelled()
    with pytest.raises(CalculationCancelled):calculate(fixture(),progress=cancelled)
