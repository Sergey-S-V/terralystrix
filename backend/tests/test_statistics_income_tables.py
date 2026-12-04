from datetime import datetime,timezone
import pytest
from app import statistics_income_tables as tables
from app.statistics_periods import period_order

@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):monkeypatch.setattr(tables,'now',lambda:datetime(2026,10,12,tzinfo=timezone.utc))

def series():
    return [('Среднедушевые денежные доходы населения г. Москвы1)',None,None),
            (None,'Рублей в месяц2)','в % к предыдущему периоду'),
            ('2025 год3)',None,None),('Год',60000,118.7),
            ('2026 год',None,None),('I квартал3)',65000,119),('II квартал4)',70000,108),('IV квартал',90000,125)]

def test_vertical_quarter_series_uses_currency_column_and_completed_period():
    row=tables.vertical(series(),'Moscow','official')
    assert row['value']==70000 and row['period']=='2026-Q2'
    assert row['territory_code']=='45000000'

def test_invalid_latest_cell_cannot_be_borrowed_from_percent_column():
    rows=series();rows[6]=('II квартал4)',None,130)
    result=tables.vertical(rows,'Moscow','official')
    assert result['period']=='2026-Q1' and result['value']==65000

def test_wrong_region_or_percentage_only_series_not_accepted():
    rows=series();rows[0]=('Среднедушевые денежные доходы населения Московской области',None,None)
    assert tables.vertical(rows,'Moscow','official') is None
    rows=series();rows[1]=(None,'в % к предыдущему году',None)
    assert tables.vertical(rows,'Moscow','official') is None

def prose(period='июне',value='59306,8'):
    return f'<h1>Доходы Ростовской области</h1><p>Среднедушевые денежные доходы населения области в январе-{period} 2026 года составили {value} рублей в месяц.</p>'.encode()

def test_half_year_is_not_relabelled_as_quarter():
    row=tables.parse_html(prose(),'Rostov','official')
    assert row['period']=='2026-H1' and row['value']==59306.8
    assert period_order('2026-Q1')<period_order(row['period'])<period_order('2026-Q3')

def test_current_incomplete_annual_statement_is_rejected():
    with pytest.raises(ValueError):tables.parse_html(prose('декабре'),'Rostov','official')

def test_html_conflicts_wrong_units_or_territory_are_rejected():
    with pytest.raises(ValueError):tables.parse_html(prose()+prose(value='62000'),'Rostov','official')
    with pytest.raises(ValueError):tables.parse_html(prose().replace('рублей в месяц'.encode(),b'%'),'Rostov','official')
    with pytest.raises(ValueError):tables.parse_html(prose().replace('Ростовской'.encode(),'Московской'.encode()),'Rostov','official')

def test_annual_and_halfyear_share_end_but_keep_period_identity():
    assert period_order('2025-Q4')<period_order('2025-H2')<period_order('2025')<period_order('2026-Q1')
