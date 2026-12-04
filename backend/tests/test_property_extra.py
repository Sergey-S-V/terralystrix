import json
from app.property_extra import centrekom_card,icx_card,icx_pin,period

def product(period_label='112 700 ₽/мес',city='Ростов-на-Дону'):
    data={'@type':'Product','name':'SYNTHETIC OFFICE','category':'Офисы','additionalProperty':[{'name':'Площадь','value':66.3}],
          'offers':{'price':112700,'priceCurrency':'RUB','businessFunction':'http://purl.org/goodrelations/v1#LeaseOut','availableAtOrFrom':{'address':{'addressLocality':city,'streetAddress':'SYNTHETIC, 1'}}}}
    return ('<script type="application/ld+json">'+json.dumps(data)+'</script><p>'+period_label+'</p>').encode()

def test_centrkom_requires_matching_visible_price_period_and_correct_city():
    row=centrekom_card(product(),'https://centrkom-rostov.ru/catalog/1','2026-10-12')
    assert row['rent_period']=='month' and row['price_unit']=='total' and row['area_m2']==66.3
    assert centrekom_card(product('112 700 ₽'),'https://centrkom-rostov.ru/catalog/1','2026-10-12')['rent_period'] is None
    assert centrekom_card(product('999 ₽/мес'),'https://centrkom-rostov.ru/catalog/1','2026-10-12')['rent_period'] is None
    assert centrekom_card(product(city='Другой город'),'https://centrkom-rostov.ru/catalog/1','2026-10-12') is None

def test_icx_never_infers_annual_period_from_catalogue_context():
    body='<h2>Аренда торговой площади 115 кв.м</h2><li class="iprice">Стоимость аренды 18 900 ₽/м²</li><p class="address">Москва, улица Бианки, 13</p>'.encode()
    row=icx_card(body,'https://icx.ru/bc/bianki-13/1/','2026-10-12',(37.36,55.60),'https://icx.ru/bc/bianki-13/')
    assert row['price_unit']=='per_m2' and row['price_rub']==18900 and row['rent_period'] is None
    assert row['coordinate_status']=='source_pin' and row['availability']=='unknown'
    assert icx_card(body,'https://icx.ru/bc/bianki-13/1/','2026-10-12',None,'https://icx.ru/bc/bianki-13/') is None

def test_icx_pin_outside_study_area_is_rejected():
    assert icx_pin(b'center: {lat: 55.602988, lng: 37.369377}')==(37.369377,55.602988)
    assert icx_pin(b'center: {lat: 55.75, lng: 37.61}') is None
    assert period('123 RUB/month')=='month' and period('123 ₽/м² в год')=='year'
