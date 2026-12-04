import pytest
from shapely.geometry import box,mapping
from app import routing
from app.adapters import AdapterError

def test_route_geometry_and_boundary_coverage_are_explicit(monkeypatch):
 graph={'id':'synthetic-graph','bbox':[37.56,55.72,37.69,55.82]}
 value={'features':[{'properties':{'contour':10},'geometry':mapping(box(37.60,55.76,37.62,55.78))},{'properties':{'type':'snapped'},'geometry':{'type':'MultiPoint','coordinates':[[37.61,55.77]]}}]}
 monkeypatch.setattr(routing,'request',lambda action,body:value)
 zone,info=routing.isochrone({'lon':37.61,'lat':55.77},'pedestrian',10,5,graph)
 assert info['graph_boundary_partial'] is False and info['minutes']==10
 assert info['snap_max_distance_m']==0
 value['features'][0]['geometry']=mapping(box(37.56,55.76,37.62,55.78))
 _,info=routing.isochrone({'lon':37.61,'lat':55.77},'pedestrian',10,5,graph)
 assert info['graph_boundary_partial'] is True
 value['features'][0]['properties']['contour']=5
 with pytest.raises(AdapterError,match='интервал'):routing.isochrone({'lon':37.61,'lat':55.77},'pedestrian',10,5,graph)

def test_unavailable_graph_never_returns_circle(monkeypatch):
 def unavailable(action,body):raise AdapterError('routing_unavailable','no routing')
 monkeypatch.setattr(routing,'request',unavailable)
 with pytest.raises(AdapterError,match='no routing'):routing.isochrone({'lon':37.61,'lat':55.77},'pedestrian',10,5,{'id':'test','bbox':[37.56,55.72,37.69,55.82]})
