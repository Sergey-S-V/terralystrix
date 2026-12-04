from app.source_comparisons import compare_records
from app.extra_catalogues import parse_extract
from app.adapters import AdapterError
import pytest,json

def record(identity,name,lon=37.61,**fields):
 return {'external_id':identity,'name':name,'lon':lon,'lat':55.77,'categories':['retail'],**fields}

def test_shared_feed_is_not_independent_and_matching_keeps_ambiguity():
 a=record('overture-id','Винлаб',upstream_sources=[{'dataset':'AllThePlaces','record_id':'global-hash'}])
 b=record('atp:local','Винлаб',upstream_sources=[{'dataset':'AllThePlaces','record_id':'global-hash','provider':'winelab_ru'}],phone='+70000000000')
 distant=record('far','Винлаб',lon=37.62)
 result=compare_records([a],[b,distant],'overture','alltheplaces',32637,75)
 row=result['rows'][0]
 assert row['kind']=='shared_feed' and row['independent_evidence'] is False
 assert row['additional_fields']=={'phone':'+70000000000'} and result['summary']['right_unmatched']==1
 assert 'phone' not in a # Comparison never mutates observation.

def test_many_to_one_and_unknown_independence_are_explicit():
 a=record('1','Кофейня');b=record('2','Кофейня');right=record('3','Кофейня',address='Другой адрес')
 result=compare_records([a,b],[right],'osm','overture',32637,75)
 assert result['summary']['matched_left']==2 and result['summary']['matched_unique_right']==1
 assert result['rows'][0]['independent_evidence']=='unknown'
 reordered=compare_records([b,a],[right],'osm','overture',32637,75)
 assert reordered['summary']==result['summary']

def test_current_taxonomy_and_provider_license_are_preserved():
 feature={'type':'Feature','geometry':{'type':'Point','coordinates':[37.61,55.77]},'properties':{'id':'real-id','names':{'primary':'Кафе'},'taxonomy':{'hierarchy':['food_and_drink','coffee_shop'],'primary':'coffee_shop'},'sources':[{'dataset':'Foursquare','record_id':'fsq-id','license':'Apache-2.0'}]}}
 row=parse_extract(json.dumps({'type':'FeatureCollection','features':[feature]}).encode(),'overture')[0]
 assert row['categories']==['food'] and row['upstream_sources'][0]['license']=='Apache-2.0'
 del feature['properties']['taxonomy']
 with pytest.raises(AdapterError,match='taxonomy'):parse_extract(json.dumps({'type':'FeatureCollection','features':[feature]}).encode(),'overture')
