import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import jobs


def test_backup_endpoints_are_removed(monkeypatch):
    # Route removal is a unit check; middleware maintenance storage is unrelated.
    from app import database_reset
    monkeypatch.setattr(database_reset,'maintenance',lambda session:False)
    client = TestClient(app)
    assert client.get('/api/backups').status_code == 404
    assert client.post('/api/backups?request_key=removed-control', json={}).status_code == 404
    assert '/api/backups' not in app.openapi()['paths']


def test_backup_enqueue_rejected_and_legacy_periodic_does_not_touch_database(monkeypatch):
    def forbidden():
        raise AssertionError('Removed backup task must not open a database transaction')
    monkeypatch.setattr(jobs, 'transaction', forbidden)
    with pytest.raises(ValueError, match='удалено'):
        jobs.enqueue('backup', {'request_key': 'removed-control'})
    jobs.retired_backup(timestamp=0)
