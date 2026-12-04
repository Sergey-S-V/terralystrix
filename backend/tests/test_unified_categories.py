from copy import deepcopy
import pytest
from pydantic import ValidationError
from app.categories import BY_ID, Category, ROWS, enrich, matches, selection, source_scope
from app.schemas import AnalysisIn, CollectionIn


@pytest.mark.parametrize('tags,expected',[
    ({'shop':'bakery'},['bakery','retail']),
    ({'amenity':'car_wash'},['car_wash','auto']),
    ({'shop':'hairdresser','hairdresser':'barber'},['barbershop','hairdresser','beauty','services']),
    ({'healthcare':'laboratory'},['laboratory','health']),
    ({'leisure':'fitness_centre'},['fitness','sport']),
    ({'tourism':'hostel'},['hostel','accommodation']),
    ({'taxonomy':{'primary':'pizza_restaurant'}},['pizza','food']),
])
def test_specific_types_and_parents_share_one_registry(tags,expected):
    row=enrich({'name':'Synthetic','categories_raw':tags,'categories':['services']})
    assert set(expected)<=set(row['categories'])
    assert set(row['categories'])<=set(BY_ID)


def test_multiselect_is_union_and_parent_matches_children_without_duplicates():
    rows=[enrich({'id':'a','categories_raw':{'shop':'bakery'}}),enrich({'id':'b','categories_raw':{'amenity':'pharmacy'}}),enrich({'id':'c','categories_raw':{'shop':'outpost'}})]
    assert [r['id'] for r in rows if matches(r,['bakery','pharmacy'])]==['a','b']
    assert [r['id'] for r in rows if matches(r,['retail','bakery'])]==['a']
    assert matches(rows[0],[]) and not matches(rows[2],['bakery'])


def test_explicit_type_does_not_infer_other_business_from_ambiguous_name():
    row=enrich({'name':'Кофе Аптека','categories_raw':{'amenity':'car_wash'}})
    assert row['categories']==['auto','car_wash']
    locker=enrich({'name':'Постамат Ozon','categories_raw':{'amenity':'parcel_locker'}})
    assert 'pickup_point' not in locker['categories']


def test_provider_category_is_used_but_query_is_not():
    assert 'car_service' in enrich({'name':'ИП Иванов','provider_category':'Автосервис','categories':['services']})['categories']
    assert 'car_service' not in enrich({'name':'ИП Иванов','query_category':'Автосервис','categories':['services']})['categories']


def test_old_observation_is_reclassified_without_mutating_raw_source():
    raw={'name':'Synthetic','categories':['retail'],'categories_raw':{'shop':'florist'}};before=deepcopy(raw)
    assert enrich(raw)['categories']==['flowers','retail']
    assert raw==before


def test_registry_has_unique_ids_valid_parents_and_no_cycles():
    assert len(ROWS)>70 and len(BY_ID)==len(ROWS)==len(Category)
    for r in ROWS:
        seen=set();key=r['id']
        while key:
            assert key not in seen;seen.add(key);key=BY_ID[key]['parent']
    assert 'bakery' in source_scope(['retail'])
    assert 'pharmacy' not in source_scope(['retail'])


def test_api_accepts_full_enum_and_rejects_typos():
    payload={'project_id':'p','candidate_ids':['c'],'request_key':'t','categories':['bakery','car_wash']}
    assert AnalysisIn(**payload).categories==[Category.BAKERY,Category.CAR_WASH]
    assert CollectionIn(project_id='p',source='osm',request_key='t',categories=['fitness']).categories==[Category.FITNESS]
    with pytest.raises(ValidationError):AnalysisIn(**{**payload,'categories':['made_up_business']})
    with pytest.raises(ValueError):selection('coffee,unknown')
    assert selection('coffee,coffee,pharmacy')==['coffee','pharmacy']


def test_economy_membership_and_every_category_has_an_automatic_model():
    from app.business_opportunities import calculate
    from test_business_opportunities import fixture
    data=fixture();baseline=calculate(data);cell=baseline['cells'][21]
    data['places']=[{'name':'Synthetic','lon':cell['lon'],'lat':cell['lat'],'categories_raw':{'amenity':'cafe'}}]
    result=calculate(data);categories=result['cells'][21]['categories']
    assert categories['coffee']['competitors']==categories['food']['competitors']==1
    assert set(result['profiles'])==set(BY_ID)
    bakery=categories['bakery']
    assert bakery['model_available'] and bakery['score'] is not None
    assert all(s['profit_rub'] is not None for s in bakery['scenarios'].values())
    assert categories['food']['selected_format'] in BY_ID
    assert categories['food']['assumptions']['category_id']==categories['food']['selected_format']
    assert not bakery['decision_evidence']['investment_recommendation']
    assert cell['best_category'] is None or cell['best_category'] in BY_ID


def test_financial_type_is_stable_when_display_name_changes():
    from app.business_opportunities import finance,PROFILES
    original=finance(PROFILES['pickup_point'],1000,2000,60000,45000,'base')
    renamed=finance({**PROFILES['pickup_point'],'label':'Пункты выдачи заказов'},1000,2000,60000,45000,'base')
    assert renamed==original and renamed['revenue_rub']==80000
