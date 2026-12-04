from datetime import date
import pytest
from app.models import now
from app.growth_forecast import calculate,completion_date
from app.construction_sources import parse_card


def home(**kwargs):
    return {'key':'building','planned_flats':100,'commissioning_date':'2027-01-01','observed_at':now().isoformat(),'status':'planned',**kwargs}


def test_future_homes_gradual_occupancy_and_delay_scenarios():
    result=calculate([home()],{'people':1000,'year':2020,'status':'available'},date(2026,10,12))
    assert result['timeline'][0]['scenarios']['base']['additional_residents']==0
    later=result['timeline'][2]['scenarios']
    assert later['slow']['additional_residents']<later['base']['additional_residents']<later['fast']['additional_residents']
    assert later['base']['conditional_sales_growth_percent']>0
    assert result['probability_of_success'] is None
    assert all(r['scenarios']['fast']['additional_residents']<=320 for r in result['timeline'])


def test_missing_dates_or_flats_and_past_homes_cannot_invent_growth():
    rows=[home(key='a',planned_flats=None),home(key='b',commissioning_date=None),home(key='c',commissioning_date='2025-12-31')]
    result=calculate(rows,{'people':1000},date(2026,10,12))
    assert result['status']=='sensitivity' and len(result['excluded_homes'])==3
    assert result['eligible_homes']==[] and result['reference_cohort']['flats']==100


def test_no_percentage_from_partial_population_and_duplicate_home():
    result=calculate([home(),home()],{'people':1000,'status':'partial'},date(2026,10,12))
    assert len(result['eligible_homes'])==1
    assert result['baseline_normalized'] is True and result['comparison_population']==1000


def test_year_only_date_uses_conservative_year_end():
    assert completion_date('2027')==date(2027,12,31)
    assert completion_date('2027-02')==date(2027,2,28)


def test_public_card_does_not_confuse_apartments_with_other_counts():
    body=b'''<h1>Building</h1><div class="NewbuildGeneralPair"><span>Type</span><b>wrong</b></div>'''
    with pytest.raises(ValueError):parse_card(body,'https://www.realestate.ru/novostroyka/building-1/','2026-10-12')


def public_card(updated='07.08.2026'):
    import json
    pairs={'Тип объекта':'Многоквартирный дом','Количество квартир':'804','Количество нежилых помещений':'584','Среднее количество квартир на этаже':'13','Дата сдачи':'31.03.2027','Последнее обновление проектной декларации':updated}
    text='<h1>Первый Московский (ф.7.2 к.3)</h1>'+''.join(f'<div class="NewbuildGeneralPair"><span>{key}</span><b>{value}</b></div>' for key,value in pairs.items())
    text+='<script class="NewbuildMapData" type="application/json">'+json.dumps({'building':{'longitude':37.367698,'latitude':55.596900,'address':'Московский, Лаптева, 3'}})+'</script>'
    return text.encode()


def test_observed_card_extracts_total_apartments_and_declaration_period():
    row=parse_card(public_card(),'https://www.realestate.ru/novostroyka/building-968/','2026-10-12T12:00:00Z')
    assert row['planned_flats']==804 and row['commissioning_date']=='2027-03-31'
    assert row['quality_status']=='secondary_single_source' and row['lon']==37.367698


def test_stale_declaration_not_rejuvenated_by_new_download():
    with pytest.raises(ValueError,match='устарела'):parse_card(public_card('07.08.2024'),'https://www.realestate.ru/novostroyka/building-968/','2026-10-12T12:00:00Z')


def test_conflicting_duplicate_is_not_counted_and_latest_revision_wins():
    from datetime import timedelta
    conflicting=[home(planned_flats=100),home(planned_flats=200)]
    # Use an identical observation timestamp to represent unresolved same-version conflict.
    conflicting[1]['observed_at']=conflicting[0]['observed_at']
    result=calculate(conflicting,{'people':1000},date(2026,10,12))
    assert result['eligible_homes']==[] and 'Конфликт' in result['excluded_homes'][0]['reason']
    conflicting[0]['observed_at']=(now()-timedelta(days=1)).isoformat()
    result=calculate(conflicting,{'people':1000},date(2026,10,12))
    assert result['eligible_homes'][0]['planned_flats']==200


def test_source_exhaustion_always_returns_explicit_sensitivity_result():
    result=calculate([],None,date(2026,10,12))
    assert result['status']=='sensitivity' and len(result['timeline'])==6
    assert result['eligible_homes']==[] and result['baseline_normalized']
    assert result['timeline'][-1]['scenarios']['base']['conditional_sales_growth_percent']>0


def test_observed_residential_construction_uses_labeled_estimates_but_not_warehouse():
    row=home(status='osm_construction_observed',is_residential=True,planned_flats=None,commissioning_date=None)
    result=calculate([row],{'people':1000},date(2026,10,12))
    assert result['status']=='estimated_scenario' and result['modeled_homes']==1
    assert result['eligible_homes'][0]['flat_count_estimated'] and result['eligible_homes'][0]['completion_date_estimated']
    row['is_residential']=False
    result=calculate([row],{'people':1000},date(2026,10,12))
    assert result['status']=='sensitivity' and result['eligible_homes']==[]


def test_unavailable_refresh_uses_historical_future_plan_with_its_original_date():
    row=home(status='planned_secondary_source',observed_at='2024-01-01T00:00:00Z',declaration_updated_at='2024-01-01')
    result=calculate([row],{'people':1000},date(2026,10,12))
    assert result['status']=='estimated_scenario' and result['historical_homes']==1
    assert result['eligible_homes'][0]['observed_at']=='2024-01-01T00:00:00Z'
    assert result['eligible_homes'][0]['quality_status']=='historical_plan_scenario'
