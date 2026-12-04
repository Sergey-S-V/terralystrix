from types import SimpleNamespace
import pytest
from app.entity_resolution import assess,address_key,same_address,compose

def row(name='Ozon',**fields):
    return {'name':name,'categories_raw':{'shop':'outpost'},'categories':['retail'],'lon':37.36,'lat':55.60,'address':None,**fields}

def test_tight_identity_can_enrich_missing_address_but_brand_alone_does_not_merge_distant_branches():
    assert assess(row(),row(address='Московский, ул. Москвитина, 7'),9)['confident']
    assert not assess(row(),row(address='Московский, ул. Москвитина, 7'),11)['confident']
    assert not assess(row(),row(),41)['possible']
    assert not assess(row(),row('Wildberries'),1)['confident']

def test_precise_address_allows_larger_distance_and_corpus_conflicts_block_tight_matches():
    a=row(address='Москва, улица Москвитина, 7')
    b=row(address='Московский, ул. Москвитина, 7, этаж 1')
    assert assess(a,b,24)['confident']
    assert not assess(a,b,26)['confident']
    assert not assess(a,row(address='Московский, ул. Москвитина, 9'),1)['confident']
    assert not assess(row(address='Москвитина, 7, корп. 1'),row(address='Москвитина, 7, корпус 2'),1)['confident']
    assert not assess(row(address='Москвитина, 7, офис 1'),row(address='Москвитина, 7, офис 2'),1)['confident']

def test_address_parsing_does_not_mistake_transit_or_floor_number_for_house():
    assert same_address(address_key('Московский, ул. Москвитина, 7, Остановка Улица Москвитина, автобус №866. Вход у подъезда4'),address_key('Москва, улица Москвитина, 7'))
    assert address_key('Москва') is None
    assert not same_address(address_key('Москва, Заводская улица, 7'),address_key('Москва, Заводской переулок, 7'))
    assert same_address(address_key('Москва, Заводская улица, 7'),address_key('Ростов, ул. Заводская, 7'))
    assert not assess(row(address='Неоднозначный адрес'),row(address='Другой адрес'),1)['confident']

def test_native_type_contact_and_generic_name_are_not_ignored():
    assert not assess(row(),row(categories_raw={'office':'yes'}),1)['confident']
    assert not assess(row(phone='+7 900 111-22-33'),row(phone='+7 900 999-22-33'),1)['confident']
    assert not assess(row('Аптека',categories_raw={'amenity':'pharmacy'}),row('Аптека',categories_raw={'amenity':'pharmacy'}),1)['confident']
    a=row('Аптека',categories_raw={'amenity':'pharmacy'},phone='+7 900 111-22-33',address='Москвитина, 7')
    b={**a,'phone':'8 (900) 111-22-33'}
    assert assess(a,b,20)['confident']

def test_public_org_reference_is_stronger_than_similar_spelling_but_not_business_type_conflict():
    a=row('ПВЗ Озон',website='https://yandex.ru/maps/org/ozon/123/')
    b=row('Ozon',source_url='https://yandex.com/maps/org/ozon/123/')
    assert assess(a,b,29)['rule']=='shared_yandex_card_reference'
    assert not assess(a,{**b,'categories_raw':{'amenity':'cafe'}},1)['confident']

def obs(ident,source,fields):
    return SimpleNamespace(id=ident,source_id=source,external_id='1' if source=='osm' else '2',dataset_id='d'+ident,fields=fields)

def test_field_enrichment_retains_conflicts_and_raw_source_data():
    root=SimpleNamespace(source_key='osm:p:1')
    first=row(phone='+7 900 111-22-33',website='https://company.example',observed_at='2026-10-01')
    second=row(address='Московский, Москвитина, 7',phone='+7 900 222-22-33',opening_hours='Mo-Su 09:00-21:00',observed_at='2026-10-11')
    a,b=obs('a','osm',first),obs('b','yandex_browser',second)
    value=compose(root,[a,b],[{'id':'secondary'}])
    assert value['phone']==first['phone']
    assert value['address']==second['address'] and value['field_sources']['address']['source_id']=='yandex_browser'
    assert value['opening_hours']==second['opening_hours']
    assert len(value['field_conflicts']['phone'])==2
    assert value['observed_at']=='2026-10-01' # Do not pretend every old field became fresh.
    assert first['address'] is None and second['phone']=='+7 900 222-22-33'
    assert 'sources' not in first and 'sources' not in second

def test_unmerge_restores_single_provider_and_secondary_manual_correction_is_not_lost():
    root=SimpleNamespace(source_key='osm:p:1')
    a=obs('a','osm',row(phone=None))
    b=obs('b','yandex_browser',row(phone='OLD'))
    merged=compose(root,[a,b],[{'id':'secondary'}],{'b':{'place_id':'secondary','values':{'phone':'CORRECTED'}}})
    assert merged['phone']=='CORRECTED' and merged['field_sources']['phone']['source_id']=='manual'
    restored=compose(root,[a],[])
    assert restored==a.fields and 'merged_members' not in restored
