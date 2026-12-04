from app.location_reports import price_matrix, safe_url, TITLES, source_label

def test_prices_use_exclusive_bins_and_keep_unknown_floor():
    rows=[{'deal_type':'rent','area_m2':60,'price_m2_month':v,'property_type':'office'} for v in (100,200,900)]
    result=price_matrix(rows,'rent')
    assert result==[{'type':'office','floor':'Не указан','area':'60–120','count':3,'min':100,'median':200,'max':900}]
    assert price_matrix(rows,'sale')==[]

def test_pdf_links_and_template():
    assert len(TITLES)==26
    assert safe_url('https://example.org/offer/1')
    assert safe_url('javascript:alert(1)') is None
    assert safe_url('https://user:password@example.org') is None
    assert source_label({'sources':[{'source_id':'osm'},{'source_id':'yandex_browser'}]})=='OpenStreetMap, Яндекс Карты'
