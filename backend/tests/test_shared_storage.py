from types import SimpleNamespace
import pytest
from app import shared_storage


def test_storage_rejects_directory_outside_application_data(monkeypatch,tmp_path):
    root=tmp_path/'data';root.mkdir()
    monkeypatch.setattr(shared_storage,'settings',SimpleNamespace(data_dir=root))
    with pytest.raises(ValueError,match='вне рабочего'):shared_storage.directory(tmp_path/'outside')
    assert not (tmp_path/'outside').exists()


def test_storage_initializes_only_application_output_namespaces(monkeypatch,tmp_path):
    monkeypatch.setattr(shared_storage,'settings',SimpleNamespace(data_dir=tmp_path))
    document=tmp_path/'user-document.txt';document.write_text('preserved')
    shared_storage.prepare()
    assert (tmp_path/'prepared/research').is_dir()
    assert (tmp_path/'raw/construction-public').is_dir()
    assert document.read_text()=='preserved'
