from app.property_jobs import candidate_sources


def test_property_sources_are_ordered_by_city():
    assert candidate_sources('rostov') == ['rbn-rostov', 'centrkom-rostov','donmt-rostov','yandex-realty-rostov']
    assert candidate_sources('moskovsky') == ['gde-moskovsky', 'icx-moskovsky']


def test_explicit_source_keeps_only_requested_source():
    assert candidate_sources('rostov', 'centrkom-rostov') == ['centrkom-rostov']
