import pytest
from app.report_estimates import age_profile,income_profile,REGIONS,derive
from app.location_reports import publish

def test_profiles_conserve_shares_and_do_not_invent_updated_year():
    for region in REGIONS.values():
        assert sum(age_profile(region['age_counts']).values())==pytest.approx(100)
        assert region['year']==2024
    low=income_profile(30000);high=income_profile(90000)
    assert sum(low.values())==pytest.approx(100)
    assert high['От 100 тыс. руб.']>low['От 100 тыс. руб.']

def test_scenarios_are_explicit_and_no_population_blocks_pdf():
    data={'calculation':{'population':{'people':2500}},'objects':[],'population_grid':{'features':[]},'context':[{'kind':'demography','region':'Rostov','rows':[{'key':'per_capita_income','value':48031.1}]}]}
    estimates=derive(data)
    assert estimates['households']==1000
    assert estimates['workers']==0
    assert estimates['walking_people_hour']==pytest.approx(2500*2*.05/24)
    assert estimates['assumptions']['household_size_range']==[2,3.2]
    assert data['mobile_analytics']['status']=='estimated'
    data['calculation']['population']['people']=None
    with pytest.raises(ValueError,match='слой населения'):derive(data)
    with pytest.raises(ValueError,match='пустого PDF'):publish({'mobile_analytics':{'status':'unavailable'}})


def test_report_prefers_annual_over_same_year_quarter_then_new_year():
    rows=[{'key':'per_capita_income_annual','value':60000,'period':'2025'},
          {'key':'per_capita_income_quarter','value':50000,'period':'2025-Q4'}]
    data={'calculation':{'population':{'people':2500}},'objects':[],'population_grid':{'features':[]},
          'context':[{'kind':'demography','region':'Rostov','rows':rows}]}
    assert derive(data)['mean_income_rub']==60000
    rows.append({'key':'per_capita_income_new','value':70000,'period':'2026-Q1'})
    assert derive(data)['mean_income_rub']==70000

def test_official_household_mean_is_a_dated_scenario_basis_and_keeps_mixed_input_periods():
    rows=[{'key':'per_capita_income','value':60000,'period':'2026-H1'},
          {'key':'households_mean_size','value':2.1,'unit':'человек на домохозяйство','period':'2021-10-01','territory_name':'город Ростов-на-Дону','territory_code':'60701000','source_sha256':'SYNTHETIC verified hash','source_url':'https://61.rosstat.gov.ru/SYNTHETIC.xlsx'}]
    data={'city':'Ростов-на-Дону','calculation':{'population':{'people':2100,'year':2020}},'objects':[],'population_grid':{'features':[]},'context':[{'kind':'demography','region':'Rostov','rows':rows}]}
    estimates=derive(data)
    assert estimates['households']==1000 and estimates['mean_household_income_rub']==126000
    assert estimates['household_basis']['method']=='census_reference_assumption'
    assert estimates['household_basis']['period']=='2021-10-01'
    mobile=data['mobile_analytics']
    assert mobile['status']=='estimated' and mobile['period_start'] is None and mobile['period_end'] is None
    assert mobile['input_periods']['income_period']=='2026-H1' and mobile['input_periods']['demographic_year']==2024
    assert mobile['input_periods']['population_year']==2020
