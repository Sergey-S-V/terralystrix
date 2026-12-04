import json

import pytest

from app.adapters import AdapterError
from app.yandex_browser import build_search_url, parse_public_page


def test_builds_only_fixed_public_maps_url_from_bbox():
    url = build_search_url("Москва", (37.34, 55.59, 37.38, 55.62), "продукты")
    assert url.startswith("https://yandex.ru/maps/?")
    assert "text=" in url and "ll=37.360000%2C55.605000" in url


@pytest.mark.parametrize("bbox", [(0, 0, 0, 1), (181, 0, 182, 1), (0, 91, 1, 92), (0, 0, float("nan"), 1)])
def test_rejects_invalid_bbox(bbox):
    with pytest.raises(AdapterError):
        build_search_url("Москва", bbox, "продукты")


def test_extracts_public_org_fields_and_only_schema_geo_as_coordinates():
    payload = {
        "@context": "https://schema.org",
        "@type": "LocalBusiness",
        "name": "Магазин у метро",
        "url": "https://yandex.ru/maps/org/shop/123456/",
        "identifier": "123456",
        "category": "Магазин",
        "address": {"@type": "PostalAddress", "addressLocality": "Москва", "streetAddress": "Москвитина, 7"},
        "geo": {"@type": "GeoCoordinates", "latitude": 55.601, "longitude": 37.361},
    }
    html = '<script type="application/ld+json">' + json.dumps(payload, ensure_ascii=False) + "</script>"
    rows = parse_public_page(html, "https://yandex.ru/maps/?ll=1,2&spn=3,4", observed_at="2026-10-11T00:00:00Z")
    assert rows == [{
        "name": "Магазин у метро", "address": "Москва, Москвитина, 7", "category": "Магазин",
        "source_url": "https://yandex.ru/maps/org/shop/123456/", "business_id": "123456",
        "observed_at": "2026-10-11T00:00:00Z", "lon": 37.361, "lat": 55.601,
        "coordinate_source": "schema.org Organization.geo",
    }]


def test_visible_org_link_is_retained_unlocated_and_viewport_is_not_used_as_poi_coordinate():
    html = '''<div class="card"><a href="/maps/org/sosedniy_magazin/98765/">Соседний магазин</a>
    <span class="address">Москвитина, 9</span></div>'''
    rows = parse_public_page(html, "https://yandex.ru/maps/?ll=37.36%2C55.60&spn=1,1", visible_org_links=[{
        "href": "/maps/org/sosedniy_magazin/98765/", "name": "Соседний магазин", "address": "Москвитина, 9"
    }])
    assert len(rows) == 1
    assert rows[0]["name"] == "Соседний магазин"
    assert rows[0]["business_id"] == "98765"
    assert rows[0]["lon"] is rows[0]["lat"] is None
    assert rows[0]["coordinate_source"] is None


def test_excludes_house_place_and_external_schema_urls_even_with_geo():
    objects = [
        {"@type": "Place", "name": "Дом 7", "url": "https://yandex.ru/maps/geo/dom/12345/",
         "geo": {"latitude": 55.6, "longitude": 37.3}},
        {"@type": "LocalBusiness", "name": "Внешний объект", "url": "https://example.com/shop/12345",
         "geo": {"latitude": 55.6, "longitude": 37.3}},
    ]
    html = '<script type="application/ld+json">' + json.dumps(objects, ensure_ascii=False) + "</script>"
    assert parse_public_page(html, "https://yandex.ru/maps/") == []


def test_rejects_reviews_gallery_external_and_generic_foto_links():
    candidates = [
        {"href": "/maps/org/shop/12345/reviews/", "name": "Магазин"},
        {"href": "/maps/org/shop/12345/gallery/", "name": "Магазин"},
        {"href": "https://example.com/maps/org/shop/12345/", "name": "Внешний"},
        {"href": "/maps/org/shop/12345/", "name": "Foto"},
    ]
    assert parse_public_page("", "https://yandex.ru/maps/", visible_org_links=candidates) == []


def test_details_parser_uses_visible_title_address_category_without_coordinates():
    rows = parse_public_page("<html></html>", "https://yandex.ru/maps/org/shop/12345/", visible_details={
        "name": "Магазин", "address": "Москвитина, 7", "category": "Продукты"
    })
    assert len(rows) == 1
    assert rows[0]["business_id"] == "12345"
    assert rows[0]["name"] == "Магазин"
    assert rows[0]["address"] == "Москвитина, 7"
    assert rows[0]["category"] == "Продукты"
    assert rows[0]["lon"] is rows[0]["lat"] is None


def test_jsonld_identifier_is_derived_from_canonical_org_url_when_missing():
    schema = {"@type": "Organization", "name": "Пункт", "url": "/maps/org/punkt/54321/"}
    html = '<script type="application/ld+json">' + json.dumps(schema, ensure_ascii=False) + "</script>"
    rows = parse_public_page(html, "https://yandex.ru/maps/")
    assert len(rows) == 1
    assert rows[0]["business_id"] == "54321"


def test_business_id_requires_canonical_https_yandex_org_path():
    from app.yandex_browser import canonical_business_id

    assert canonical_business_id("https://yandex.ru/maps/org/shop/12/") == "12"
    assert canonical_business_id("https://yandex.ru/maps/geo/shop/12/") is None
    assert canonical_business_id("https://example.com/maps/org/shop/12/") is None
    assert canonical_business_id("https://yandex.ru/maps/org/shop/12/reviews/") is None


def test_rejects_oversized_page():
    with pytest.raises(AdapterError, match="размера"):
        parse_public_page(b"x" * 1_500_001, "https://yandex.ru/maps/")

def test_public_route_coordinates_require_destination_org_identity_not_viewport():
    from app.yandex_browser import route_destination
    url='https://yandex.com/maps/103817/moskovsky/?ll=1%2C2&mode=routes&rtext=~55.598458%2C37.362046&ruri=~ymapsbm1%3A%2F%2Forg%3Foid%3D192214874181'
    assert route_destination(url,'192214874181')==(37.362046,55.598458)
    assert route_destination(url,'999') is None
    assert route_destination(url.replace('rtext=~','rtext=55,37~'),'192214874181') is None
    assert route_destination(url.replace('yandex.com','example.com'),'192214874181') is None
    assert route_destination(url.replace('55.598458','nan'),'192214874181') is None
    assert route_destination('https://yandex.com/maps/?ll=37.3,55.6','192214874181') is None

def test_retry_after_supports_seconds_dates_and_invalid_headers():
    from datetime import datetime,UTC
    from app.yandex_browser import retry_after_seconds
    now=datetime(2026,10,11,14,0,tzinfo=UTC)
    assert retry_after_seconds('3600',now)==3600
    assert retry_after_seconds('Sun, 11 Oct 2026 14:01:00 GMT',now)==60
    assert retry_after_seconds('Sun, 11 Oct 2026 13:01:00 GMT',now)==0
    assert retry_after_seconds('unknown',now) is None

def test_public_maps_renderer_can_load_its_observed_static_scripts():
    from types import SimpleNamespace
    from app.yandex_browser import _request_is_public_asset,canonical_business_id
    asset=SimpleNamespace(url='https://maps.yastatic.net/react/19.2.1/react-with-dom.min.js',resource_type='script')
    assert _request_is_public_asset(asset)
    assert not _request_is_public_asset(SimpleNamespace(url=asset.url,resource_type='document'))
    assert not _request_is_public_asset(SimpleNamespace(url='https://evil.example/script.js',resource_type='script'))
    assert canonical_business_id('https://maps.yastatic.net/maps/org/fixture/123/') is None

def test_public_contacts_are_extracted_without_guessing_website_or_working_hours():
    schema={'@type':'Organization','@id':'https://yandex.ru/maps/org/shop/123/','name':'SYNTHETIC STORE','telephone':'+7 900 111-22-33','url':'https://company.example/shops/123','openingHours':['Mo-Fr 09:00-21:00','Sa 10:00-18:00'],'description':'Public description'}
    html='<script type="application/ld+json">'+json.dumps(schema)+'</script>'
    r=parse_public_page(html,'https://yandex.ru/maps/org/shop/123/')[0]
    assert r['phone']==schema['telephone'] and r['website']==schema['url']
    assert r['opening_hours']=='Mo-Fr 09:00-21:00; Sa 10:00-18:00'
    assert r['description']=='Public description'
    schema['url']='javascript:alert(1)'
    r=parse_public_page('<script type="application/ld+json">'+json.dumps(schema)+'</script>','https://yandex.ru/maps/org/shop/123/')[0]
    assert 'website' not in r
