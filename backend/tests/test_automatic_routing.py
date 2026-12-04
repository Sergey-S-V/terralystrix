import json
from types import SimpleNamespace
from xml.etree import ElementTree as ET
import pytest
from shapely.geometry import box, mapping
from app import automatic_routing as ar
from app import routing


def road_payload():
    return {'elements':[
        {'type':'node','id':1,'lat':47.2,'lon':39.6,'tags':{'barrier':'gate','access':'private'}},
        {'type':'node','id':2,'lat':47.201,'lon':39.601},
        {'type':'way','id':3,'nodes':[1,2],'tags':{'highway':'footway','foot':'yes'}},
        {'type':'relation','id':4,'members':[{'type':'way','ref':3,'role':'from'},{'type':'node','ref':1,'role':'via'},{'type':'way','ref':3,'role':'to'}],
         'tags':{'type':'restriction','restriction':'no_u_turn'}}]}


def test_road_topology_access_and_restrictions_survive_conversion():
    xml,counts=ar.osm_xml(json.dumps(road_payload()))
    tree=ET.fromstring(xml)
    assert counts==dict(nodes=2,ways=1,relations=1)
    assert [n.attrib['ref'] for n in tree.find('way').findall('nd')]==['1','2']
    assert tree.find('node/tag[@k="access"]').attrib['v']=='private'
    assert len(tree.find('relation').findall('member'))==3


def test_partial_road_response_and_missing_nodes_are_rejected():
    payload=road_payload();payload['elements'].pop(0)
    with pytest.raises(ValueError,match='узлы'):ar.osm_xml(json.dumps(payload))
    payload=road_payload();payload['remark']='timeout'
    with pytest.raises(ValueError,match='Неполный'):ar.osm_xml(json.dumps(payload))


def test_graph_scope_has_buffer_and_resource_limit():
    project=SimpleNamespace(territory_geojson=mapping(box(39.60,47.20,39.62,47.22)),analysis_crs=32637)
    assert ar.scope(project).covers(box(39.60,47.20,39.62,47.22))
    assert ar.scope(project).area>box(39.60,47.20,39.62,47.22).area*5
    project.territory_geojson=mapping(box(39,47,40,48))
    with pytest.raises(ValueError,match='100 км'):ar.scope(project)


def test_auto_graph_routes_through_fixed_proxy_and_key(monkeypatch):
    calls=[]
    monkeypatch.setattr(routing,'request',lambda *a,**kw:calls.append((a,kw)))
    routing.graph_request({'id':'auto-'+'a'*24,'engine_service':'routing-auto'},'status')
    assert calls==[(('status',None),dict(service='routing-auto',graph_key='auto-'+'a'*24))]


def test_builder_rejects_external_paths_and_untrusted_graph_keys(tmp_path):
    import importlib.util
    from pathlib import Path
    script=Path(__file__).parents[2]/'infra/automatic_routing_service.py'
    if not script.is_file():pytest.skip('Infrastructure script available on host')
    spec=importlib.util.spec_from_file_location('routing_service',script);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    module.ROOT=tmp_path
    with pytest.raises(ValueError):module.source_path('../outside.pbf')
    with pytest.raises(ValueError):module.checked('../../project')


def test_full_reset_waits_for_matching_routing_acknowledgement(tmp_path,monkeypatch):
    from app import database_reset as reset
    import time
    monkeypatch.setattr(reset,'settings',SimpleNamespace(data_dir=tmp_path))
    (tmp_path/'.routing-heartbeat').write_text(json.dumps({'last_seen':time.time()}))
    (tmp_path/'.routing-maintenance').write_text('current-reset')
    assert reset.routing_busy()
    (tmp_path/'.routing-idle').write_text('old-reset')
    assert reset.routing_busy()
    (tmp_path/'.routing-idle').write_text('current-reset')
    assert not reset.routing_busy()


def test_clear_files_preserves_reset_barrier_until_database_commit(tmp_path,monkeypatch):
    from app import database_reset as reset
    from app import shared_storage
    monkeypatch.setattr(reset,'settings',SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(shared_storage,'prepare',lambda:None)
    (tmp_path/'.installation.json').write_text('{}')
    (tmp_path/'.routing-maintenance').write_text('barrier')
    (tmp_path/'source.json').write_text('{}')
    reset.clear_files(tmp_path)
    assert (tmp_path/'.routing-maintenance').read_text()=='barrier'
    assert not (tmp_path/'source.json').exists()
