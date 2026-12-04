import json
from datetime import UTC, datetime, timedelta

from app import main


def test_demography_discovery_scans_new_context_slugs(monkeypatch, tmp_path):
    prepared = tmp_path / 'prepared'
    prepared.mkdir()
    (prepared / 'context-novosibirsk-demography.json').write_text(json.dumps({
        'source': 'Росстат',
        'region': 'Novosibirsk',
        'rows': [{'key': 'household_single', 'value': 10, 'territory_name': 'Новосибирск'}],
    }), encoding='utf-8')
    (prepared / 'context-rostov-demography.json').write_text(json.dumps({
        'source': 'Ростовстат',
        'region': 'Rostov',
        'rows': [{'key': 'population', 'value': 100}],
    }), encoding='utf-8')
    monkeypatch.setattr(main.settings, 'data_dir', tmp_path)

    rows = main.discover_demography_sources('Новосибирск')

    assert len(rows) == 1
    assert rows[0]['source_id'] == 'rosstat'
    assert rows[0]['household_types_available'] is True


def test_demography_discovery_uses_moscow_alias_for_moskovsky(monkeypatch, tmp_path):
    prepared = tmp_path / 'prepared'
    prepared.mkdir()
    (prepared / 'context-moskovsky-demography.json').write_text(json.dumps({
        'source': 'Мосстат / Росстат',
        'region': 'Moscow',
        'rows': [{'key': 'population', 'value': 100}],
    }), encoding='utf-8')
    monkeypatch.setattr(main.settings, 'data_dir', tmp_path)

    rows = main.discover_demography_sources('Московский, Новая Москва')

    assert len(rows) == 1
    assert rows[0]['quality_status'] == 'available_aggregate'


def test_demography_discovery_accepts_declared_household_rows(monkeypatch, tmp_path):
    prepared = tmp_path / 'prepared'
    prepared.mkdir()
    (prepared / 'context-kazan-demography.json').write_text(json.dumps({
        'source': 'Росстат',
        'city': 'Казань',
        'region': 'Kazan',
        'households': [{'key': 'family_with_children', 'value': 42}],
    }), encoding='utf-8')
    monkeypatch.setattr(main.settings, 'data_dir', tmp_path)

    rows = main.discover_demography_sources('Казань')

    assert rows[0]['household_types_available'] is True
    assert rows[0]['household_rows'][0]['key'] == 'family_with_children'


def test_demography_discovery_marks_old_context_stale(monkeypatch, tmp_path):
    prepared = tmp_path / 'prepared'
    prepared.mkdir()
    (prepared / 'context-kazan-demography.json').write_text(json.dumps({
        'source': 'Росстат',
        'city': 'Казань',
        'observed_at': (datetime.now(UTC) - timedelta(days=731)).isoformat(),
        'rows': [{'key': 'population', 'value': 100}],
    }), encoding='utf-8')
    monkeypatch.setattr(main.settings, 'data_dir', tmp_path)

    rows = main.discover_demography_sources('Казань')

    assert rows[0]['quality_status'] == 'stale'
    assert rows[0]['freshness_days'] >= 731


def test_similar_city_names_do_not_import_foreign_region(monkeypatch,tmp_path):
    prepared=tmp_path/'prepared';prepared.mkdir()
    (prepared/'context-rostov-demography.json').write_text(json.dumps({'region':'Rostov','rows':[{'key':'population','territory_code':'60701000','territory_name':'Ростов-на-Дону','value':1}]}),encoding='utf-8')
    (prepared/'context-moskovsky-demography.json').write_text(json.dumps({'region':'Moscow','rows':[{'key':'population','territory_code':'45000000','value':1}]}),encoding='utf-8')
    monkeypatch.setattr(main.settings,'data_dir',tmp_path)
    for city in ('Ростов','Ростов Великий','Московская область','Московский район Санкт-Петербурга',''):
        assert main.discover_demography_sources(city)==[]
    assert len(main.discover_demography_sources('Ростов-на-Дону'))==1
    assert len(main.discover_demography_sources('Московский, Новая Москва'))==1
