import pytest
from shapely.geometry import box,mapping
from app.mobile_report import validate_aggregates

def data():
    return {'schema_version':'mobile-aggregates/1','source':'test aggregate provider','period_start':'2026-01-01','period_end':'2026-01-31','cells':[{'cell_id':'a','geometry':mapping(box(37.30,55.59,37.31,55.60)),'residents':100,'workers':None,'gender':{'Мужчины':60,'Женщины':40},'interests':{'Интерес 1':80,'Интерес 2':70}}]}

def test_absent_values_remain_unknown_and_overlapping_interests_are_allowed():
    result=validate_aggregates(data(),box(37.2,55.5,37.5,55.8))
    assert result['cells'][0]['workers'] is None
    assert 'income' not in result['cells'][0]
    assert validate_aggregates(data(),box(39,47,40,48))['cells']==[]

def test_percentages_period_and_duplicates_rejected():
    raw=data();raw['cells'][0]['gender']['Мужчины']=70
    with pytest.raises(ValueError,match='100%'):validate_aggregates(raw,box(37.2,55.5,37.5,55.8))
    raw=data();raw['period_end']='2025-01-01'
    with pytest.raises(ValueError,match='период'):validate_aggregates(raw,box(37.2,55.5,37.5,55.8))
    raw=data();raw['cells']*=2
    with pytest.raises(ValueError,match='ID'):validate_aggregates(raw,box(37.2,55.5,37.5,55.8))
