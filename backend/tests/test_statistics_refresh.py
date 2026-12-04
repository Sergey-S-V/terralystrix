import io,json
from types import SimpleNamespace
import pytest
from openpyxl import Workbook
from app import statistics_refresh as stats
from app.models import now


def workbook(name='Москва',title='Среднедушевые денежные доходы населения, рублей в месяц',value=170001):
    book=Workbook();sheet=book.active
    sheet.append([title]);sheet.append(['Регион',2024,2025]);sheet.append([name,150000,value])
    output=io.BytesIO();book.save(output);return output.getvalue()


def test_extracts_latest_annual_income_without_changing_territory():
    row=stats.parse_income(workbook(),'Moscow','https://rosstat.gov.ru/table.xlsx')
    assert row['value']==170001 and row['period']=='2025'
    assert row['territory_code']=='45000000'


@pytest.mark.parametrize('name,title,value',[
 ('Московская область','Среднедушевые денежные доходы, рублей в месяц',170001),
 ('Москва','Среднедушевые денежные доходы в процентах к предыдущему году',118.7),
 ('Москва','Среднедушевые денежные доходы, рублей в месяц, I квартал',170001),
])
def test_rejects_wrong_scope_units_quarter_or_invalid_value(name,title,value):
    with pytest.raises(ValueError):stats.parse_income(workbook(name,title,value),'Moscow','source')


def test_invalid_latest_value_does_not_get_assigned_to_latest_year():
    row=stats.parse_income(workbook(value=float('inf')),'Moscow','source')
    assert row['period']=='2024' and row['value']==150000


def test_automatic_fallback_publishes_numeric_value_and_provenance(monkeypatch,tmp_path):
    monkeypatch.setattr(stats,'settings',SimpleNamespace(data_dir=tmp_path))
    calls=[]
    def fetch(url,*args,**kwargs):
        calls.append(url)
        if url==stats.INDEXES['Moscow'][0]:raise ValueError('HTTP 429')
        if url.endswith('.xlsx'):body=workbook()
        else:body=b'<a href="/storage/mediabank/income.xlsx">'+ 'Среднедушевые денежные доходы'.encode()+b'</a>'
        return body,{'checksum':'source-hash','observed_at':now().isoformat()}
    monkeypatch.setattr(stats,'fetch',fetch)
    result=stats.refresh('Moscow')
    assert result['status']=='updated' and result['attempts'][0]['status']=='unavailable'
    payload=json.loads((tmp_path/'prepared/context-auto-moscow-income.json').read_text(encoding='utf-8'))
    assert payload['rows'][0]['value']==170001
    assert payload['rows'][0]['source_sha256']=='source-hash'
    assert len(list((tmp_path/'raw/statistics-refresh').glob('*.xlsx')))==1
    assert stats.refresh('Moscow')['check_reused'] and len(calls)==5


def test_failed_refresh_preserves_previous_value(monkeypatch,tmp_path):
    monkeypatch.setattr(stats,'settings',SimpleNamespace(data_dir=tmp_path))
    path=tmp_path/'prepared/context-auto-moscow-income.json';path.parent.mkdir()
    path.write_text('previous immutable content')
    def fail(*args,**kwargs):raise ValueError('source unavailable')
    monkeypatch.setattr(stats,'fetch',fail)
    result=stats.refresh('Moscow')
    assert result['status']=='retained_previous' and len(result['attempts'])==len(stats.INDEXES['Moscow'])
    assert path.read_text()=='previous immutable content'


def test_conflicting_and_older_statistics_cannot_replace_previous():
    old={'key':'per_capita_income','value':60000,'period':'2025'}
    row=lambda value,period:{'key':'per_capita_income','value':value,'period':period}
    assert stats.select_update([row(70000,'2026-Q1')],[old])[1]=='selected'
    assert stats.select_update([row(55000,'2025-Q4')],[old])[1]=='older_publication'
    assert stats.select_update([row(61000,'2025')],[old])[1]=='unconfirmed_revision'
    assert stats.select_update([row(70000,'2026-Q1'),row(71000,'2026-Q1')],[old])[1]=='conflicting_providers'


def test_discovery_prefers_recent_documents_without_assigning_their_year():
    body=''.join(f'<a href="/storage/mediabank/income-{year}.xlsx">Среднедушевые денежные доходы {year}</a>'
                 for year in (2021,2022,2023,2024,2025,2026)).encode()
    urls=stats.discover(body,'https://rosstat.gov.ru/')
    assert len(urls)==3 and urls[0].endswith('2026.xlsx') and urls[-1].endswith('2024.xlsx')


def test_revised_value_needs_distinct_supporting_documents():
    old={'key':'per_capita_income','value':60000,'period':'2025'}
    a={**old,'value':61000,'source_url':'regional','source_sha256':'first'}
    b={**a,'source_url':'federal'}
    assert stats.select_update([a,b],[old])[1]=='unconfirmed_revision'
    b['source_sha256']='second'
    selected,reason=stats.select_update([a,b],[old])
    assert reason=='corroborated_revision' and len(selected['corroborating_sources'])==2
