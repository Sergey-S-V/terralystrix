from datetime import date
import pytest
from app.statistics_quarterly import parse_text
from app.statistics_periods import period_order,completed_period
from app.statistics_refresh import discover


def prose(value='166 702',quarter='I',region='Москвы'):
    return f'Социально-экономическое положение {region}. Среднедушевые денежные доходы населения в {quarter} квартале 2026 года составили {value} рублей в месяц.'


def test_quarterly_income_requires_explicit_scope_period_units():
    row=parse_text(prose(),'Moscow','official')
    assert row['value']==166702 and row['period']=='2026-Q1'
    assert row['territory_code']=='45000000'
    row=parse_text(prose('52 000,5',region='Ростовской области'),'Rostov','official')
    assert row['value']==52000.5 and row['territory_code']=='60000000'


@pytest.mark.parametrize('text',[
    prose(region='Московской области'),prose('118,7'),prose(quarter='IV'),
    prose().replace('рублей в месяц','процентов'),
    prose()+' '+prose('170 000'),
])
def test_ambiguous_invalid_or_future_pdf_values_are_rejected(text):
    with pytest.raises(ValueError):parse_text(text,'Moscow','official')


def test_annual_period_orders_after_same_year_quarters():
    assert period_order('2025-Q1')<period_order('2025-Q4')<period_order('2025')<period_order('2026-Q1')
    assert completed_period('2026-Q2',date(2026,10,12))
    assert not completed_period('2026-Q4',date(2026,10,12))


def test_discovers_official_pdf_without_following_untrusted_domain():
    body=('''<a href="/storage/mediabank/report.pdf">Социально-экономическое положение Москвы</a>
    <a href="https://untrusted.example/report.pdf">Среднедушевые денежные доходы</a>''').encode()
    assert discover(body,'https://77.rosstat.gov.ru/')==['https://77.rosstat.gov.ru/storage/mediabank/report.pdf']
