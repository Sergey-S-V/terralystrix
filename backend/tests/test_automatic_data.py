import io,json,zipfile
from datetime import timedelta
from types import SimpleNamespace
from shapely.geometry import box,mapping
import pytest
from app import automatic_sources as sources
from app.adapters import AdapterError
from app.models import now
from app.auto_data import city_scope,population_choice
from app.source_quality import assess
from app.property_jobs import retain_previous
from app.gtfs_trim import trim
from app.research import parse_gtfs_zip
from test_research import _make_gtfs

def test_old_retained_offers_are_not_current_prices():
    from app.mvp import offer_freshness
    assert offer_freshness({'observed_at':(now()-timedelta(days=31)).isoformat()})=='stale'
    assert offer_freshness({'observed_at':None})=='unknown_date'
    assert offer_freshness({'observed_at':(now()+timedelta(days=2)).isoformat()})=='unknown_date'
    assert offer_freshness({'observed_at':now().isoformat()})=='recent_observation'

def response(epoch=None):
    return json.dumps({'osm3s':{'timestamp_osm_base':epoch or now().isoformat()},'elements':[]}).encode(),{'observed_at':now().isoformat(),'url':'https://test.example/'}

@pytest.mark.parametrize('kind',['transient_network','access_required','rate_limited'])
def test_overpass_uses_independent_provider_after_failure(monkeypatch,kind):
    calls=[]
    def fetch(url,*args,**kwargs):
        calls.append(url)
        if len(calls)==1:raise AdapterError(kind,'HTTP source error',120)
        return response()
    monkeypatch.setattr(sources,'fetch',fetch)
    _,meta=sources.overpass('synthetic query')
    assert calls==list(sources.OVERPASS)
    assert meta['provider_attempts'][0]['kind']==kind
    assert meta['provider_attempts'][1]['status']=='selected'

def test_new_download_does_not_make_old_osm_epoch_fresh(monkeypatch):
    calls=[]
    def fetch(url,*args,**kwargs):
        calls.append(url)
        return response((now()-timedelta(days=10)).isoformat()) if len(calls)==1 else response()
    monkeypatch.setattr(sources,'fetch',fetch)
    _,meta=sources.overpass('synthetic query')
    assert meta['provider_attempts'][0]['kind']=='stale_source'

def test_no_valid_osm_response_keeps_failure_diagnostics(monkeypatch):
    monkeypatch.setattr(sources,'fetch',lambda *args,**kwargs:(b'{"elements":[]}',{}))
    with pytest.raises(AdapterError) as caught:sources.overpass('synthetic')
    assert len(caught.value.attempts)==2

def test_quality_unknown_and_future_dates_rejected_under_age_policy():
    manifest={'coverage':mapping(box(0,0,1,1)),'observed_at':(now()+timedelta(days=1)).isoformat()}
    assert 'observation_date_unknown' in assess(manifest,max_age_days=7)['reasons']
    assert 'observation_date_unknown' in assess({'coverage':manifest['coverage']},max_age_days=7)['reasons']
    manifest.update(observed_at=now().isoformat(),data_epoch=(now()-timedelta(days=20)).isoformat())
    assert 'data_epoch_stale' in assess(manifest,max_age_days=7)['reasons']

def test_population_selection_prefers_whole_scope_then_actual_epoch():
    scope=box(37.3,55.56,37.46,55.645)
    row=lambda ident,cover,year:{'id':ident,'coverage':mapping(cover),'year':year,'units':'people_per_cell'}
    values=[row('old',scope,2020),row('new-small',box(37.37,55.60,37.4,55.63),2025),row('new',scope,2025),row('wrong-place',box(0,0,1,1),2025),row('future',scope,2035)]
    assert population_choice(values,scope)['id']=='new'
    assert population_choice(values[:2],scope,(37.38,55.61))['id']=='old'
    assert population_choice(values[3:4],scope) is None

def test_city_name_alone_cannot_attach_wrong_provider():
    assert city_scope(SimpleNamespace(city='Московский',territory_geojson=mapping(box(30,50,31,51)))) is None
    assert city_scope(SimpleNamespace(city='Московский, Новая Москва',territory_geojson=mapping(box(37.3,55.6,37.4,55.64))))=='moskovsky'

def test_partial_property_refresh_retains_original_dates_and_updates_identity(tmp_path):
    path=tmp_path/'feed.json';old='2020-01-01'
    path.write_text(json.dumps({'offers':[{'source':'a','offer_key':'unseen','observed_at':old},{'source':'a','offer_key':'seen','price_rub':1},{'source':'b','offer_key':'other'}]}))
    payload=retain_previous({'offers':[{'source':'a','offer_key':'seen','price_rub':2}],'manifest':{}},path,'a')
    assert len(payload['offers'])==2
    assert payload['offers'][0]['observed_at']==old
    assert payload['offers'][1]['price_rub']==2

def test_automatic_gtfs_trim_preserves_standard_calendar_and_transfer_restrictions(tmp_path):
    raw=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(_make_gtfs())) as original,zipfile.ZipFile(raw,'w') as output:
        for name in original.namelist():
            body=original.read(name)
            if name=='stop_times.txt':
                lines=body.decode().splitlines();body=('\n'.join([lines[0]+',pickup_type,drop_off_type',*[s+',1,0' for s in lines[1:]]])+'\n').encode()
            output.writestr(name,body)
        output.writestr('transfers.txt','from_stop_id,to_stop_id,transfer_type,min_transfer_time\ns1,s1,3,\n')
    source=tmp_path/'source.zip';source.write_bytes(raw.getvalue());target=tmp_path/'trim.zip'
    trim(source,target,(37.60,55.74,37.62,55.76))
    parsed=parse_gtfs_zip(target.read_bytes())
    assert parsed['calendar']['wk']['monday']=='1'
    assert parsed['transfers'][0]['transfer_type']=='3'
    assert parsed['stop_times'][0]['pickup_type']=='1'
    assert 's3' not in parsed['stops']
