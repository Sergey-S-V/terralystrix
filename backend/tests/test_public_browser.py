import json

import pytest

from app.public_browser import AdapterError, parse_public_page


@pytest.mark.parametrize("payload,expected", [
    ({"@context": "https://schema.org", "@type": "Offer", "name": "Офис", "price": "100000", "priceCurrency": "RUB", "availability": "https://schema.org/InStock", "cookie": "secret"},
     {"name": "Офис", "price": "100000", "priceCurrency": "RUB", "availability": "https://schema.org/InStock"}),
    ([{"@type": "Product", "name": "Павильон", "offers": {"@type": "Offer", "price": 5000}}],
     {"name": "Павильон", "price": 5000}),
])
def test_public_jsonld_fields_only(payload, expected):
    page = '<script type="application/ld+json">' + json.dumps(payload, ensure_ascii=False) + '</script>'
    rows = parse_public_page(page, "cian-rostov-commercial", "https://rostov.cian.ru/commercial/")
    assert len(rows) == 1
    assert {k: rows[0][k] for k in expected} == expected
    assert "cookie" not in rows[0]


def test_ignores_malformed_and_irrelevant_jsonld():
    page = '<script type="application/ld+json">{bad</script><script type="application/ld+json">{"@type":"WebSite","name":"site"}</script>'
    assert parse_public_page(page, "moskovsky-project", "https://client.absgroup.ru/project/pervyi-moskovskii") == []


def test_source_and_size_are_fixed():
    with pytest.raises(AdapterError):
        parse_public_page("<html></html>", "https://evil.example/", "https://evil.example/")
    with pytest.raises(AdapterError):
        parse_public_page("x" * 300001, "cian-rostov-commercial", "https://rostov.cian.ru/commercial/")
