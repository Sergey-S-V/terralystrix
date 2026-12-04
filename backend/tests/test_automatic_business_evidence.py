import json
from datetime import datetime,timezone,date
from types import SimpleNamespace
from shapely.geometry import Point,box,mapping
import pytest
from app import labour_market as labour,economic_statistics as econ
from app.business_opportunities import calculate
from app.statistics_periods import period_order
from test_business_opportunities import fixture,center

def vacancy(**changes):
    return dict(id='v',**{'job-name':'Оператор пункта выдачи','date_modify':'2026-10-12T12:00:00+0300'},
                region={'region_code':'6100000000000'},salary_min=40000,salary_max=60000,
                currency='«руб.»',schedule='Полный рабочий день',
                addresses={'address':[{'lng':39.65,'lat':47.2}]},vac_url='https://trudvsem.ru/vacancy/card/company/v')|changes

def parse_vacancy(row):
    body=json.dumps(dict(status=200,meta={'total':1},results={'vacancies':[{'vacancy':row}]})).encode()
    return labour.parse(body,'6100000000000','pickup_point','2026-10-13T00:00:00+00:00')[0]

def test_salary_evidence_keeps_range_and_discards_contacts():
    r=parse_vacancy(vacancy(contact_person='SYNTHETIC private',contact_list=[{'contact_value':'SYNTHETIC'}]))[0]
    assert r['value']==50000 and r['salary_min']==40000
    assert 'contact_person' not in r and 'contact_list' not in r

@pytest.mark.parametrize('changes',[
    {'region':{'region_code':'7700000000000'}},{'currency':'USD'},
    {'date_modify':'2020-01-01'},{'salary_min':0},{'salary_max':30000},
    {'schedule':'Неполный рабочий день'},{'job-name':'Повар'},{'vac_url':'https://example.org/v'}])
def test_incomparable_job_offers_not_used(changes):
    rows=parse_vacancy(vacancy(**changes))
    assert not rows or all(r.get('comparable') is False and r['value'] is None for r in rows)

def test_small_or_distant_salary_sample_not_used_as_median():
    rows=parse_vacancy(vacancy());pt=Point(39.65,47.2)
    from app.geoanalysis import projected
    assert labour.salary_for(rows,'pickup_point',projected(pt,32637),32637,date(2026,10,13))['value'] is None
    rows=[{**rows[0],'key':str(i),'value':v,'salary_min':v,'salary_max':v,'comparable':True,'employer_id':str(i%2)} for i,v in enumerate([40000,50000,60000])]
    assert labour.salary_for(rows,'pickup_point',projected(pt,32637),32637,date(2026,10,13))['value']==50000
    assert labour.salary_for(rows,'coffee',projected(pt,32637),32637,date(2026,10,13))['value'] is None
    assert labour.salary_for(rows,'pickup_point',projected(Point(37,55),32637),32637,date(2026,10,13))['value'] is None

def test_official_wage_requires_territory_period_and_rubles(monkeypatch):
    monkeypatch.setattr(econ,'now',lambda:datetime(2026,10,13,tzinfo=timezone.utc))
    t='Социально-экономическое положение Ростовской области. Среднемесячная номинальная начисленная заработная п лата работников в июле 2026 года по кругу крупных организаций, сред них и малых предприятий (с учетом дорасчета) составила 79008,2 рубля.'
    r=econ.parse_text(t,'Rostov','https://61.rosstat.gov.ru/doc.pdf')[0]
    assert r['value']==79008.2 and r['period']=='2026-07'
    for bad in (t.replace('рубля','процента'),t.replace('Ростовской','Московской'),t.replace('июле','декабре')):
        with pytest.raises(ValueError):econ.parse_text(bad,'Rostov','official')
    assert period_order('2026-07')<period_order('2026-Q3')

def test_consumer_expense_period_cannot_be_mistaken_for_monthly(monkeypatch):
    monkeypatch.setattr(econ,'now',lambda:datetime(2026,10,13,tzinfo=timezone.utc))
    t='Социально-экономическое положение Ростовской области. Потребительские расходы в среднем на душу населения в II квартале 2026 года составили 30000 рублей'
    with pytest.raises(ValueError):econ.parse_text(t,'Rostov','official')
    assert econ.parse_text(t+' в месяц','Rostov','official')[0]['value']==30000

def test_official_document_discovery_reads_sibling_labels():
    body=b'<div><div><a href="/storage/mediabank/doc.pdf">PDF</a></div><div>'+ 'Социально-экономическое положение Ростовской области 2026'.encode()+b'</div></div>'
    assert econ.discover(body,'https://61.rosstat.gov.ru/folder/30195')==['https://61.rosstat.gov.ru/storage/mediabank/doc.pdf']

def test_buildings_flats_and_barriers_are_context_not_invented_people():
    from app.local_environment import parse,summarise
    body=json.dumps(dict(elements=[dict(type='way',id=1,tags={'building':'apartments','building:flats':'100'},geometry=[{'lon':39.6,'lat':47.2},{'lon':39.601,'lat':47.2},{'lon':39.601,'lat':47.201},{'lon':39.6,'lat':47.2}]),dict(type='node',id=2,tags={'entrance':'main'},lon=39.6,lat=47.2)])).encode()
    rows=parse(body,box(39.59,47.19,39.61,47.21),'2026-10-13','2026-10-13')
    r=summarise(rows)
    assert r['known_flats']==100 and r['entrances']==1
    assert not any('people' in row for row in rows)

def test_conditional_network_rates_never_become_numeric_tariffs():
    from app.business_reference_sources import parse
    body=('<html><title>ПВЗ</title><p>Доход до 10% от объёма заказов, максимум 750 рублей за товар. Общая площадь от 25 м².</p>'+'<p>Условия зависят от формата и адреса пункта выдачи.</p>'*8+'</html>').encode()
    r=parse(body,'https://market.yandex.ru/lp/market-pvz','Яндекс Маркет','2026-10-13')
    assert r['statements'] and not r['used_as_numeric_tariff']
    assert 'margin' not in r

def test_collected_wage_changes_costs_without_changing_residents():
    data=fixture();a=center(calculate(data));cell=calculate(data)['cells'][21]
    data['labour']=[dict(key=str(i),category='pickup_point',lon=cell['lon'],lat=cell['lat'],value=65000,salary_min=65000,salary_max=65000,comparable=True,employer_id=str(i%2),modified_at='2026-10-12',source_url='https://trudvsem.ru/v') for i in range(3)]
    b=center(calculate(data))
    assert b['salary']['used_value']==65000 and b['residents']==a['residents']
    assert b['scenarios']['base']['profit_rub']<a['scenarios']['base']['profit_rub']

def test_closed_competitor_is_not_active_demand_competition():
    data=fixture();cell=calculate(data)['cells'][21];data['places'].append(dict(name='Ozon',lon=cell['lon'],lat=cell['lat'],status_raw='closed',categories_raw={'shop':'parcel_pickup'}))
    assert center(calculate(data))['competitors']==0

def test_automatic_extract_reuses_immutable_scope_cache(tmp_path,monkeypatch):
    from app import extra_catalogues as extra,catalogue_discovery,config
    from app.models import now
    monkeypatch.setattr(config.settings,'data_dir',tmp_path)
    calls=[]
    def extract(*a):
        import hashlib
        b=b'{"type":"FeatureCollection","features":[]}'
        calls.append(1)
        return b,dict(checksum=hashlib.sha256(b).hexdigest(),observed_at=now().isoformat(),run='2026-10-12',archive_url='https://data.alltheplaces.xyz/data.zip')
    monkeypatch.setattr(catalogue_discovery,'extract',extract)
    budget=dict(max_bytes=1000000,max_requests=3,max_seconds=10,pause_seconds=0)
    a=extra.saved_extract('alltheplaces',box(39.6,47.2,39.61,47.21),budget,{'mode':'live'})
    b=extra.saved_extract('alltheplaces',box(39.6,47.2,39.61,47.21),budget,{'mode':'live'})
    assert a[0]==b[0] and a[2]==b[2] and len(calls)==1
