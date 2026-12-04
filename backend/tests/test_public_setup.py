"""Publication helpers must keep local credentials and existing directories safe."""
import importlib.util
from pathlib import Path
import pytest


def helper(name):
    path=Path(__file__).resolve().parents[2]/'infra'/(name+'.py')
    if not path.exists():pytest.skip('Requires the complete repository, not just the backend image')
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def test_environment_initialisation_generates_unique_secrets_and_never_overwrites(tmp_path):
    init=helper('init_env');a=tmp_path/'first';b=tmp_path/'second';a.mkdir();b.mkdir()
    first=init.create(a);second=init.create(b)
    one=dict(line.split('=',1) for line in first.read_text(encoding='utf-8').splitlines())
    two=dict(line.split('=',1) for line in second.read_text(encoding='utf-8').splitlines())
    assert len(one['POSTGRES_PASSWORD'])==64 and one['POSTGRES_PASSWORD']!=two['POSTGRES_PASSWORD']
    assert one['BESTPLACES_WORKSPACE']==a.as_posix()
    preserved=first.read_bytes()
    with pytest.raises(FileExistsError):init.create(a)
    assert first.read_bytes()==preserved


def test_release_export_rejects_existing_destination(tmp_path):
    module=helper('prepare_public_release');destination=tmp_path/'existing';destination.mkdir()
    sentinel=destination/'user-file.txt';sentinel.write_text('keep')
    with pytest.raises(ValueError,match='exists'):module.export(tmp_path/'source',destination)
    assert sentinel.read_text()=='keep'


def test_release_export_rejects_destination_inside_working_checkout(tmp_path):
    module=helper('prepare_public_release');source=tmp_path/'source';source.mkdir()
    with pytest.raises(ValueError,match='outside'):module.export(source,source/'public')
    assert not (source/'public').exists()
