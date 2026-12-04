import pytest
from shapely.geometry import box,mapping,shape
from app.intersections import calculate
from app.economics import calculate as economy
from app.economy_schemas import EconomyAssumptions

def test_overlap_symmetry_union_and_no_double_count():
    # Known rectangles in a metre projection, explicitly synthetic geometry control.
    rows=[{'candidate':{'id':id},'zone':mapping(geometry)} for id,geometry in [('a',box(10,10,10.001,10.001)),('b',box(10.0005,10,10.0015,10.001)),('c',box(10.0005,10,10.0015,10.001))]]
    result=calculate(rows,32632);reverse=calculate(rows[::-1],32632)
    assert result==reverse
    ab=next(r for r in result['pairs'] if r['left_id']=='a' and r['right_id']=='b')
    overlap=next(r for r in result['overlap_with_other_zones'] if r['candidate_id']=='a')
    assert overlap['area_m2']==pytest.approx(ab['area_m2'])
    assert ab['fraction_of_left']==pytest.approx(.5,rel=.001)
    assert result['all_zones_union']['area_m2']<sum(r['area_m2'] for r in result['pairs'])*2
    assert all(r['population'] is None for r in result['pairs'])
    assert calculate(rows,32632,check_cancel=lambda:False) is None

def test_economy_period_units_zero_missing_and_explicit_plan():
    candidate={'premises':{'rent_rub':16800,'rent_unit':'per_m2','rent_period':'year','area_m2':70}}
    assumptions=EconomyAssumptions(other_fixed_rub=1200000,other_fixed_period='year',average_check_rub=500,contribution_margin=.4,working_days_month=30,planned_transactions_day=40).model_dump()
    result=economy(candidate,assumptions)
    assert result['monthly_rent_rub']==98000 and result['monthly_fixed_cost_rub']==198000
    assert result['break_even_revenue_month_rub']==495000 and result['break_even_transactions_month']==990
    assert result['break_even_transactions_day']==33 and result['planned_operating_result_month_rub']==42000
    zero=economy(candidate,{**assumptions,'contribution_margin':0})
    assert zero['status']=='zero_margin' and zero['break_even_revenue_month_rub'] is None
    missing=economy({'premises':{}},{**assumptions,'contribution_margin':None})
    assert missing['status']=='missing_inputs' and missing['monthly_rent_rub'] is None
    override=economy(candidate,{**assumptions,'use_candidate_rent':False,'rent_rub_total':1176000,'rent_period':'year'})
    assert override['monthly_rent_rub']==result['monthly_rent_rub']
    with pytest.raises(ValueError):EconomyAssumptions(contribution_margin=1.1)
    with pytest.raises(ValueError):EconomyAssumptions(average_check_rub=0)
    with pytest.raises(ValueError):economy(candidate,{**assumptions,'contribution_margin':1e-323})
