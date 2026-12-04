from datetime import date

from app import research_routes


def test_current_gtfs_falls_back_to_previous_active_version(monkeypatch):
    rows = [
        {'id': 'new', 'data': {'feed_start': '2026-10-01', 'feed_end': '2026-10-05'}},
        {'id': 'old', 'data': {'feed_start': '2026-01-01', 'feed_end': '2026-12-31'}},
    ]
    monkeypatch.setattr(research_routes, 'versions', lambda *args, **kwargs: rows)
    assert research_routes.current_gtfs('project', date(2026, 10, 12))['id'] == 'old'


def test_current_gtfs_returns_none_when_no_feed_covers_date(monkeypatch):
    rows = [{'id': 'expired', 'data': {'feed_start': '2026-01-01', 'feed_end': '2026-01-02'}}]
    monkeypatch.setattr(research_routes, 'versions', lambda *args, **kwargs: rows)
    assert research_routes.current_gtfs('project', date(2026, 10, 12)) is None
