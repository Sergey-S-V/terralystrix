from datetime import datetime, timedelta, timezone

from app.source_quality import assess, choose


def test_rejects_empty_coverage_and_missing_required_field():
    result = assess({'status': 'published'}, required_fields=('source',))
    assert result['quality_status'] == 'rejected'
    assert 'coverage_missing' in result['reasons']
    assert 'required_missing:source' in result['reasons']


def test_choose_prefers_freshest_usable_candidate_and_keeps_diagnostics():
    old = (datetime.now(timezone.utc) - timedelta(days=4)).isoformat()
    selected, checked = choose([
        {'id': 'old', 'manifest': {'source': 'a', 'coverage': {'type': 'Polygon'}, 'observed_at': old}},
        {'id': 'new', 'manifest': {'source': 'b', 'coverage': {'type': 'Polygon'}, 'observed_at': datetime.now(timezone.utc).isoformat()}},
        {'id': 'bad', 'manifest': {'source': 'c', 'status': 'empty'}},
    ], required_fields=('source',))
    assert selected['id'] == 'new'
    assert len(checked) == 3
    assert checked[2]['quality']['quality_status'] == 'rejected'


def test_rejects_stale_manifest_when_limit_is_set():
    observed = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    result = assess({'source': 'a', 'coverage': {'type': 'Polygon'}, 'observed_at': observed}, max_age_days=2)
    assert result['quality_status'] == 'rejected'
    assert 'stale' in result['reasons']
