import pytest
from shapely.geometry import box,mapping
from app.routing_registry import choose
from app.adapters import AdapterError

def test_separate_graphs_follow_project_territory_and_explicit_choice():
    moscow={'id':'m','coverage':mapping(box(37.3,55.5,37.9,55.9))}
    kazan={'id':'k','coverage':mapping(box(49.04,55.745,49.2,55.83))}
    assert choose([moscow,kazan],box(49.10,55.77,49.15,55.80))['id']=='k'
    assert choose([kazan,moscow],box(37.60,55.76,37.62,55.78))['id']=='m'
    with pytest.raises(ValueError):choose([moscow,kazan],box(49.10,55.77,49.15,55.80),'m')
    with pytest.raises(AdapterError):choose([moscow,kazan],box(82.9,55,83,55.1))
