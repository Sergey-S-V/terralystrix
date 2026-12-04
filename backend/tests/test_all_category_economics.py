from copy import deepcopy
import pytest
from app.categories import BY_ID
from app.business_models import PROFILES,profiles_for
from app.business_opportunities import calculate,SCENARIOS
from app.economic_demand import monthly_volume
from app.labour_market import ROLES
from test_business_opportunities import fixture


@pytest.fixture(scope='module')
def calculated():return calculate(fixture())


def test_all_categories_have_distinct_format_models_and_salary_roles():
    assert set(PROFILES)==set(BY_ID)
    assert all(p['model_available'] and p['capacity_month']>0 and p['salary_category'] in ROLES for p in PROFILES.values())
    assert PROFILES['dentist']['capital']>PROFILES['nails']['capital']
    assert PROFILES['kindergarten']['model']=='subscription'
    assert PROFILES['accounting']['model']=='business_clients'
    assert PROFILES['hotel']['model']=='occupancy'
    assert not PROFILES['hotel']['comparison_eligible']


def test_every_cell_and_progress_covers_the_complete_registry(calculated):
    assert set(calculated['category_summary'])==set(BY_ID)
    for key,row in calculated['category_summary'].items():
        assert row['cells_done']==len(calculated['cells'])
        assert row['money_cells']==sum(c['categories'][key]['score'] is not None for c in calculated['cells'])
    interior=calculated['cells'][21]['categories']
    assert interior['bakery']['scenarios']['base']['profit_rub'] is not None
    assert interior['retail']['aggregate']
    chosen=interior['retail']['selected_format']
    assert interior['retail']['scenarios']==interior[chosen]['scenarios']
    for cell in calculated['cells']:
        for row in cell['categories'].values():
            if row.get('aggregate') and row['competitors']:
                assert row['nearest_competitor_m']<=row['assumptions']['radius']+1


def test_capacity_and_monthly_subscription_units_are_not_daily_purchases():
    p=PROFILES['kindergarten']
    assert monthly_volume(p,1e6,SCENARIOS['base'],1,0)==p['capacity_month']
    assert monthly_volume(p,100,SCENARIOS['base'],1,0)==100*p['visits']
    hotel=PROFILES['hotel']
    assert monthly_volume(hotel,0,SCENARIOS['base'],1,0)==monthly_volume(hotel,1e6,SCENARIOS['base'],1,0)
    assert monthly_volume(hotel,0,SCENARIOS['base'],1,10)<monthly_volume(hotel,0,SCENARIOS['base'],1,0)


def test_company_clients_are_not_population_based(calculated):
    r=calculated['cells'][21]['categories']['accounting']
    assert r['captured_customers']<=1
    assert r['scenarios']['base']['orders_month']<=1


def test_absent_catalogue_does_not_create_any_money_or_ranking():
    data=fixture();data['places']=[]
    for cell in calculate(data)['cells']:
        assert cell['best_category'] is None
        for row in cell['categories'].values():
            assert row['score'] is None and row['decision']=='insufficient'
            assert row['scenarios']['base']['profit_rub'] is None
            assert row['scenarios']['base']['breakeven_orders_month'] is None


def test_parameter_enrichment_never_changes_global_profiles():
    original=deepcopy(PROFILES)
    from test_economic_parameters import source
    enriched=profiles_for({'today':'2026-10-14','economic_parameters':{'categories':{'bakery':{'state':'public_price_proxy','price_proxy':{'value':999,'provider_count':2,'sources':[source('one',400),source('two',500)]}}}}})
    assert enriched['bakery']['check']==450 and PROFILES==original
    stale=profiles_for({'today':'2027-10-14','economic_parameters':{'categories':{'bakery':enriched['bakery']['parameter_evidence']}}})
    assert stale['bakery']['check']==PROFILES['bakery']['check']
