from types import SimpleNamespace
import json
from app import population


def test_corrupt_manifest_does_not_hide_other_population_sources(monkeypatch,tmp_path):
    root=tmp_path/'published/population';root.mkdir(parents=True)
    (root/'broken.manifest.json').write_text('{invalid')
    (root/'wrong.manifest.json').write_text('[]')
    (root/'valid.manifest.json').write_text(json.dumps({'id':'valid-source'}))
    monkeypatch.setattr(population,'settings',SimpleNamespace(data_dir=tmp_path))
    assert [row['id'] for row in population.datasets()]==['valid-source']
