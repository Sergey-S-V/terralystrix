from datetime import date
from copy import deepcopy
import pytest
from app.business_evidence import rental_inputs,select_indicator
from app.business_opportunities import calculate
from test_business_opportunities import fixture,center

def rent(**changes):
    return dict(deal_type='rent',monthly_total_rub=60000,price_m2_month=1000,area_m2=60,
                observed_at='2026-10-13',availability='unknown')|changes

@pytest.mark.parametrize('changes',[
    {'observed_at':None},{'observed_at':'2020-01-01'},{'observed_at':'2026-12-01'},
    {'availability':'reported_unavailable'},{'monthly_total_rub':float('inf')},
    {'price_m2_month':500},{'area_m2':0}])
def test_ineligible_rent_cannot_change_profit(changes):
    assert rental_inputs([rent(**changes)],date(2026,10,14))[0]==[]

def test_recent_price_does_not_mean_verified_availability():
    accepted,errors=rental_inputs([rent()],date(2026,10,14))
    assert len(accepted)==1 and accepted[0]['availability']=='unknown' and sum(errors.values())==0

def indicator(**changes):
    return dict(key='average_wage_2026-07_rostov',value=79008.2,unit='рублей в месяц',  # gitleaks:allow -- public statistical indicator ID, not a credential
        territory_code='60000000',period='2026-07',source_url='https://61.rosstat.gov.ru/doc.pdf')|changes

@pytest.mark.parametrize('changes',[
    {'value':float('inf')},{'value':True},{'unit':'процентов'},{'territory_code':'45000000'},
    {'period':'2026-12'},{'period':'2020'},{'key':'not_average_wage_2026-07'}])
def test_wrong_statistical_context_is_not_financial_input(changes):
    assert select_indicator([indicator(**changes)],'average_wage','Rostov',date(2026,10,14)) is None

def test_conflicting_statistics_are_not_resolved_by_array_order():
    a=indicator();b=indicator(value=88000)
    for rows in ([a,b],[b,a]):assert select_indicator(rows,'average_wage','Rostov',date(2026,10,14)) is None
    assert select_indicator([a],'average_wage','Rostov',date(2026,10,14))==a

def test_positive_scenario_is_not_investment_recommendation():
    data=fixture();before=deepcopy(data);result=calculate(data)
    for cell in result['cells']:
        for r in cell['categories'].values():
            assert not r['decision_evidence']['investment_recommendation']
            assert not r['decision_evidence']['revenue_validated']
            assert r['decision_evidence']['gaps']
    assert data==before

def test_insufficient_local_population_does_not_publish_false_zero_sales():
    data=fixture();data['population']['features']=data['population']['features'][:1]
    result=calculate(data)
    assert any(r['decision']=='insufficient' for c in result['cells'] for r in c['categories'].values())
    for c in result['cells']:
        for r in c['categories'].values():
            if r['decision']=='insufficient':assert r['score'] is None and r['scenarios']['base']['profit_rub'] is None
