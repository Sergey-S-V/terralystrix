"""Synthetic, isolated controls for uploaded research versions (no production DB)."""
import asyncio,io,json
from contextlib import contextmanager
from types import SimpleNamespace
import pytest
from fastapi import UploadFile,HTTPException
from shapely.geometry import box,mapping
from app import research_routes as routes
from test_research import _make_gtfs

@pytest.fixture
def isolated(monkeypatch,tmp_path):
 monkeypatch.setattr(routes.settings,'data_dir',tmp_path)
 monkeypatch.setattr(routes,'project',lambda pid:SimpleNamespace(id=pid,city='Москва',territory_geojson=mapping(box(37.5,55.6,37.8,55.9)),analysis_crs=32637))
 @contextmanager
 def tx():yield SimpleNamespace(execute=lambda query:None)
 monkeypatch.setattr(routes,'transaction',tx)
 return tmp_path

def upload(kind,body,name='input.json',source='SYNTHETIC CONTROL',pid='fixture'):
 return asyncio.run(routes.import_data(pid,kind,source,None,UploadFile(filename=name,file=io.BytesIO(body))))

def test_gtfs_upload_survives_json_roundtrip_and_keeps_calendar(isolated):
 result=upload('gtfs',_make_gtfs(),'gtfs.zip')
 assert result['metadata']['feed_start']=='2026-10-01'
 feed=routes.latest('fixture','gtfs')['data']
 rows=routes.gtfs_departures(feed,'2026-10-10','23:00',37.61,55.75,500)
 assert any(r['departure_time']=='23:56:00' for r in rows)
 assert routes.datasets('fixture')['versions'][0]['active']
 assert routes.export_dataset(result['id'],'fixture').status_code==200


def test_footfall_identical_upload_reuses_version_and_bad_count_preserves_it(isolated):
 rows=[{'observation_id':'labelled-test','source':'synthetic fixture','start':'2026-10-11T09:00:00+03:00','end':'2026-10-11T09:15:00+03:00','lon':37.61,'lat':55.75,'count':30,'method':'SYNTHETIC TEST, not a measurement'}]
 body=json.dumps(rows).encode();first=upload('footfall',body);second=upload('footfall',body)
 assert first['id']==second['id'] and second['reused']
 assert len(list((isolated/'prepared/research/fixture/footfall').glob('*.json')))==2
 assert routes.latest('fixture','footfall')['data'][0]['rate_per_minute']==2
 rows[0]['count']=1.5
 with pytest.raises(HTTPException) as error:upload('footfall',json.dumps(rows).encode())
 assert error.value.status_code==400
 assert routes.latest('fixture','footfall')['id']==first['id']


def test_import_rejects_script_source_link_and_foreign_point(isolated):
 row={'key':'test','name':'Test','status':'test','source':'synthetic','observed_at':'2026-10-11','coordinate_source':'synthetic','lon':37.61,'lat':55.75,'source_url':'javascript:alert(1)'}
 with pytest.raises(HTTPException):upload('construction',json.dumps([row]).encode())
 row['source_url']='https://example.com/public';row['lon']=0
 with pytest.raises(HTTPException):upload('construction',json.dumps([row]).encode())
 assert not list(isolated.rglob('*.json'))


def test_automatic_public_data_scenario_conserves_population(isolated,monkeypatch):
 from app import mvp_routes
 @contextmanager
 def session():
  yield SimpleNamespace(scalars=lambda query:[routes.m.Candidate(id='candidate',lon=37.61,lat=55.75,name='SYNTHETIC CONTROL',properties={})])
 monkeypatch.setattr(routes,'Session',session)
 monkeypatch.setattr(mvp_routes,'overlays',lambda *args:{'population':{'status':'available','year':2020,'features':[{'geometry':mapping(box(37.609,55.749,37.611,55.751)),'properties':{'people':100}}]}})
 monkeypatch.setattr(mvp_routes,'catalogue',lambda *args,**kwargs:{'features':[{'geometry':{'type':'Point','coordinates':[37.612,55.751]},'properties':{'id':'competitor','name':'SYNTHETIC COMPETITOR'}}]})
 result=routes.automatic_demand(routes.AutomaticDemandInput(project_id='fixture',population_dataset_id='synthetic-grid'))
 assert result['status']=='scenario' and result['population_year']==2020
 assert result['conservation_error']<1e-9
 allocated=result['candidates'][0]['allocated_residents_model']
 assert 0<allocated<100 and result['competitor_residents_model']>0 and result['outside_residents_model']>0
 assert allocated+result['competitor_residents_model']+result['outside_residents_model']==pytest.approx(100)
 assert routes.latest('fixture','automatic_demand')['data']['result']=={k:v for k,v in result.items() if k!='snapshot_id'}


def test_quality_uses_actual_offer_feed_contract(isolated,monkeypatch):
 from app import mvp_routes
 monkeypatch.setattr(mvp_routes,'catalogue',lambda *args,**kwargs:{'features':[{'properties':{'address':None,'observed_at':'2026-10-11'}}],'quality':{'completeness':'unknown'}})
 monkeypatch.setattr(mvp_routes,'offer_feed',lambda *args,**kwargs:{'offers':[],'unresolved_count':7,'source_count':7})
 result=routes.quality('fixture')
 assert result['missing_address']==1 and result['missing_date']==0
 assert result['offers']['unresolved']==7 and result['offers']['unknown_rent_period']==0
