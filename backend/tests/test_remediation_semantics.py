from types import SimpleNamespace
import pytest
from app.reports import monthly_rent
from app.schemas import PremisesIn
from app.context_scope import family

def test_unspecified_period_is_not_monthly_rent():
    assert PremisesIn(rent_rub=12000).rent_period is None
    assert monthly_rent({'premises':{'rent_rub':12000}}) is None
    assert monthly_rent({'premises':{'rent_rub':12000,'rent_period':'year'}})==1000
    assert monthly_rent({'premises':{'rent_rub':100,'rent_period':'month','rent_unit':'per_m2','area_m2':10}})==1000

def test_household_scope_not_selected_from_name_fragment():
    assert family('Ростов') is None
    assert family('Московская область') is None
    assert family('г. Ростов-на-Дону')=='rostov'

def test_automatic_demand_separates_own_network_and_deduplicates_linked_poi(monkeypatch):
    from app import research_routes as route,mvp_routes
    from shapely.geometry import mapping,box
    p=SimpleNamespace(id='p',analysis_crs=32637)
    points=[SimpleNamespace(id='new',name='New',kind='candidate',lon=37.3,lat=55.6,properties={}),SimpleNamespace(id='own',name='Own',kind='own',lon=37.301,lat=55.6,properties={'linked_place_id':'store'})]
    class FakeSession:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def scalars(self,*args):return points
    monkeypatch.setattr(route,'project',lambda _:p)
    monkeypatch.setattr(route,'Session',FakeSession)
    monkeypatch.setattr(route,'save',lambda *args:{'id':'snapshot'})
    monkeypatch.setattr(mvp_routes,'overlays',lambda *args:{'population':{'status':'available','features':[{'geometry':mapping(box(37.299,55.599,37.302,55.602)),'properties':{'people':100}}]}})
    monkeypatch.setattr(mvp_routes,'catalogue',lambda *args,**kw:{'features':[{'properties':{'id':'store'},'geometry':{'coordinates':[37.301,55.6]}}]})
    result=route.automatic_demand(route.AutomaticDemandInput(project_id='p',population_dataset_id='pop'))
    assert [r['id'] for r in result['candidates']]==['new']
    assert result['competitors']==0 and result['own_network_count']==1
    assert result['own_network_residents_model']>0
    assert result['population_total']==pytest.approx(result['candidates'][0]['allocated_residents_model']+result['own_network_residents_model']+result['outside_residents_model'])
