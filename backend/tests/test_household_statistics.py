import io,json
from types import SimpleNamespace
from openpyxl import Workbook
import pytest
from app import household_statistics as census
from app.models import now

def workbook(name='г. Москва - городские населенные пункты',total=100,mean=3.1,single=20):
    book=Workbook();s=book.active
    s.append(['2. ЧАСТНЫЕ ДОМОХОЗЯЙСТВА ПО РАЗМЕРУ ДОМОХОЗЯЙСТВА'])
    s.append([None,'Число частных домохо-зяйств','В них чис-\nленность членов частных домохозяйств',None,None,None,None,None,None,None,'Средний размер частного домохозяйства, человек'])
    s.append([None,None,None,'1\nчеловека','2\nчеловек','3\nчеловек','4\nчеловек','5\nчеловек','6 и более человек'])
    s.append([None,None,None,None,None,None,None,None,'число домохо-зяйств','в них лиц'])
    s.append([name,total,310,single,25,20,15,10,10,70,mean])
    out=io.BytesIO();book.save(out);return out.getvalue()

def profile(value=3.1,url='one',digest='one'):
    p=census.parse(workbook(mean=value),'Moscow',url)[0]
    p.update(source_url=url,source_sha256=digest)
    p['rows']=[{**r,'source_sha256':digest} for r in p['rows']]
    return p

def test_parse_preserves_census_epoch_units_and_exact_original_territory():
    p=profile();rows={r['key']:r for r in p['rows']}
    assert p['period']=='2021-10-01' and p['territory_code']=='45000000'
    assert rows['households_total']['value']==100
    assert rows['households_members']['value']==310
    assert rows['households_single']['value']==20
    assert rows['households_mean_size']['value']==3.1
    assert rows['households_mean_size']['unit']=='человек на домохозяйство'
    assert not any('children' in r['key'] or 'couple' in r['key'] for r in p['rows'])

@pytest.mark.parametrize('kwargs',[{'name':'Московская область'},{'total':99},{'mean':2.5},{'single':20.5}])
def test_wrong_territory_inconsistent_totals_or_noninteger_counts_rejected(kwargs):
    with pytest.raises(ValueError):census.parse(workbook(**kwargs),'Moscow','official')

def test_conflicting_providers_keep_previous_profile():
    old=profile();a=profile();b=profile();b['rows'][0]['value']=200
    selected,conflicts=census.reconcile([a,b],[old])
    assert selected==[old] and conflicts[0]['reason']=='conflicting_providers'

def test_changed_same_epoch_requires_distinct_corroboration():
    old=profile();a=profile(url='regional',digest='a');a['rows'][0]['value']=200
    chosen,conflicts=census.reconcile([a],[old]);assert chosen==[old] and conflicts[0]['reason']=='unconfirmed_revision'
    b={**a,'source_url':'federal','source_sha256':'b'}
    chosen,conflicts=census.reconcile([a,b],[old]);assert not conflicts and chosen[0]['rows'][0]['value']==200

def test_domestic_city_basis_is_an_assumption_not_a_local_household_measurement():
    rows=profile()['rows'];basis=census.household_basis(rows,'Московский, Новая Москва')
    assert basis['value']==3.1 and basis['method']=='census_reference_assumption'
    assert basis['territory_name']=='город Москва'
    assert census.household_basis(rows,'Новосибирск')['value']==2.5
    for r in rows:r['source_sha256']=None
    assert census.household_basis(rows,'Московский')['method']=='default_assumption'

def test_discovery_uses_document_title_when_link_only_says_xlsx():
    body='<h1>Итоги ВПН-2020</h1><div><div><a href="/table.xlsx">XLSX</a></div><span>Таблица 2. Частные домохозяйства по размеру домохозяйства</span></div>'
    assert census.discover(body.encode(),'https://rosstat.gov.ru/')==['https://rosstat.gov.ru/table.xlsx']
    with pytest.raises(ValueError):census.discover(body.replace('ВПН-2020','ВПН-2010').encode(),'https://rosstat.gov.ru/')

def test_unattended_federal_fallback_publishes_only_validated_values(monkeypatch,tmp_path):
    monkeypatch.setattr(census,'settings',SimpleNamespace(data_dir=tmp_path));calls=[]
    def fetch(url,*args,**kwargs):
        calls.append(url)
        if url==census.INDEXES['Moscow'][0]:raise ValueError('SYNTHETIC HTTP 503')
        body=workbook() if url.endswith('.xlsx') else '<h1>Итоги ВПН-2020</h1><a href="/table.xlsx">Частные домохозяйства по размеру домохозяйства</a>'.encode()
        return body,{'observed_at':now().isoformat()}
    monkeypatch.setattr(census,'fetch',fetch)
    result=census.refresh('Moscow');assert result['status']=='updated' and result['attempts'][0]['status']=='unavailable'
    saved=json.loads((tmp_path/'prepared/context-auto-moscow-households.json').read_text(encoding='utf-8'))
    assert saved['coverage'] is None and saved['data_epoch']=='2021-10-01'
    assert saved['rows'][0]['source_sha256'] and saved['rows'][0]['value']==100
    assert census.refresh('Moscow')['check_reused'] and len(calls)==3

def test_empty_failed_refresh_cannot_overwrite_existing_context(monkeypatch,tmp_path):
    monkeypatch.setattr(census,'settings',SimpleNamespace(data_dir=tmp_path));path=tmp_path/'prepared/context-auto-rostov-households.json';path.parent.mkdir();path.write_text('SYNTHETIC PREVIOUS CONTENT')
    def fail(*args,**kwargs):raise ValueError('SYNTHETIC source unavailable')
    monkeypatch.setattr(census,'fetch',fail)
    assert census.refresh('Rostov')['status']=='retained_previous'
    assert path.read_text()=='SYNTHETIC PREVIOUS CONTENT'
