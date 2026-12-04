import json
from types import SimpleNamespace
from urllib.parse import urlparse,parse_qs
import pytest
from shapely.geometry import box,mapping
from app.mvp import normalize_offer,latest_offers
from app import labour_market as labour
from app.models import now


def offer(**changes):
    return dict(source='a',offer_key='1',deal_type='rent',rent_period='month',price_rub=50000,area_m2=50,
                lon=39.65,lat=47.2,address='Тестовая улица, 1')|changes


@pytest.mark.parametrize('field',['price_rub','area_m2','lon','lat'])
def test_boolean_does_not_become_numeric_quote_or_coordinate(field):
    with pytest.raises(ValueError):normalize_offer(offer(**{field:True}))


def test_null_legacy_premises_does_not_crash_valid_top_level_quote():
    assert normalize_offer(offer(premises=None))['monthly_total_rub']==50000


@pytest.mark.parametrize('premises',[False,[],1,'not-an-object'])
def test_invalid_legacy_container_is_a_handled_validation_error(premises):
    with pytest.raises(ValueError,match='premises'):normalize_offer(offer(premises=premises))


def test_same_building_pin_with_conflicting_address_is_not_merged():
    rows=[offer(),offer(source='b',offer_key='2',address='Тестовая улица, 2')]
    assert len(latest_offers(rows))==2


def test_same_building_pin_with_different_floors_is_not_merged():
    rows=[offer(floor=0),offer(source='b',offer_key='2',floor=1)]
    assert len(latest_offers(rows))==2
    rows[1]['floor']=0
    assert len(latest_offers(rows))==1


def test_late_profession_receives_budget_before_recently_attempted_roles(tmp_path,monkeypatch):
    from app import research_routes
    monkeypatch.setattr(research_routes,'save',lambda *args:None)
    monkeypatch.setattr(labour,'settings',SimpleNamespace(data_dir=tmp_path))
    path=tmp_path/'prepared/labour/rostov.json';path.parent.mkdir(parents=True)
    checked={role:now().isoformat() for role in labour.ROLES};checked['food']='2026-10-01T00:00:00+00:00'
    path.write_text(json.dumps({'version':labour.VERSION,'status':'unavailable','observed_at':'2026-10-01',
                               'rows':[],'category_last_requested_at':checked}))
    calls=[]
    def fetch(url,*args,**kwargs):
        calls.append(parse_qs(urlparse(url).query)['text'][0]);return b'{}',{'observed_at':now().isoformat()}
    monkeypatch.setattr(labour,'fetch',fetch)
    monkeypatch.setattr(labour,'parse',lambda *args:([],0))
    p=SimpleNamespace(id='project',analysis_crs=32637,territory_geojson=mapping(box(39.6,47.15,39.7,47.25)))
    labour.refresh(p,'rostov')
    assert calls[0]=='повар'
    assert set(json.loads(path.read_text())['category_last_requested_at'])==set(labour.ROLES)
