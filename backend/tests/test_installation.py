from types import SimpleNamespace
import pytest
from app import installation

def test_binding_rejects_foreign_store_or_workspace():
    record={'storage_id':'one','workspace':'C:/Work/Terralystrix'}
    installation.validate_binding(record,'one','c:\\Work\\Terralystrix')
    with pytest.raises(ValueError,match='другой'):installation.validate_binding(record,'two','C:/Work/Terralystrix')
    with pytest.raises(ValueError,match='другой'):installation.validate_binding(record,'one','C:/Other/Terralystrix')

def test_storage_identity_survives_restart_without_copying_data(monkeypatch,tmp_path):
    monkeypatch.setattr(installation,'settings',SimpleNamespace(data_dir=tmp_path))
    identity=installation.storage_identity()
    assert installation.storage_identity()==identity
    assert [p.name for p in tmp_path.iterdir()]==['.installation.json']
