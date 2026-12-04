import json
from app.mvp import classify_poi
from app.extra_catalogues import parse_extract
from app.business_opportunities import category,calculate
from test_business_opportunities import fixture,center

def test_overture_primary_categories_are_not_lost_in_broad_groups():
    for primary,expected in [('cafe','coffee'),('grocery_store','grocery'),('pharmacy','pharmacy'),('beauty_salon','beauty'),('restaurant','food')]:
        row=dict(name='SYNTHETIC name',categories_raw={'taxonomy':{'primary':primary}},categories=[])
        assert category(row)==expected

def test_explicit_source_type_wins_over_name_words():
    assert classify_poi('Кофе Аптека',{'amenity':'pharmacy'})['category']=='pharmacy'
    assert classify_poi('Постамат Продукты',{'amenity':'parcel_locker'})['category']=='parcel_locker'
    assert classify_poi('Кафе компания',{'office':'company'})['category'] is None
    assert classify_poi('Магазин косметики',{'shop':'chemist'})['category'] is None
    assert classify_poi('Без названия',{'network':'ВкусВилл'})['category']=='grocery'

def test_permanent_and_temporary_closure_keep_distinct_source_meaning():
    rows=[]
    for status in ('permanently_closed','temporarily_closed','open'):
        p=dict(id=status,names={'primary':'SYNTHETIC'},taxonomy={'primary':'cafe','hierarchy':['food_and_drink']},sources=[],operating_status=status)
        body=json.dumps(dict(type='FeatureCollection',features=[dict(geometry={'type':'Point','coordinates':[39.6,47.2]},properties=p)])).encode()
        rows.append(parse_extract(body,'overture')[0])
    assert [r['status_raw'] for r in rows]==['closed','temporarily_closed','active']
    assert rows[0]['operating_status']=='permanently_closed'

def test_zero_confidence_overture_place_does_not_enter_active_competition():
    data=fixture();cell=calculate(data)['cells'][21]
    data['places'].append(dict(name='ПВЗ Ozon',source_id='overture',confidence=0,lon=cell['lon'],lat=cell['lat'],categories_raw={'shop':'parcel_pickup'}))
    assert center(calculate(data))['competitors']==0
