import json
from datetime import timedelta
from types import SimpleNamespace
from shapely.geometry import box,mapping
from app.models import now
from app.automatic_retry import business_retry
from app.routing_registry import choose
from app import labour_market as labour


def failed_job(signature='current',state='failed',minutes=1):
    return SimpleNamespace(state=state,config={'signature':signature,'horizon_years':0},updated_at=now()-timedelta(minutes=minutes),created_at=now())


def test_failed_economics_backs_off_but_changed_inputs_can_retry():
    job=failed_job();allowed,at=business_retry(job,[job],'current',now())
    assert not allowed and at>now()
    assert business_retry(job,[job],'new-input',now())==(True,None)
    assert business_retry(failed_job(minutes=6),[job],'current',now())[0]


def test_cancellation_is_not_automatically_undone_for_same_inputs():
    job=failed_job(state='cancelled')
    assert business_retry(job,[job],'current',now())==(False,None)
    assert business_retry(job,[job],'changed-input',now())==(True,None)


def test_routing_automatic_selection_prefers_newer_complete_graph():
    geometry=mapping(box(39.5,47.1,39.8,47.4))
    old=dict(id='old',coverage=geometry,source={'data_epoch':'2025-10-01T00:00:00Z'})
    new=dict(id='new',coverage=geometry,source={'data_epoch':'2026-10-01T00:00:00Z'})
    assert choose([old,new],box(39.6,47.2,39.7,47.3))['id']=='new'
    assert choose([old,new],box(39.6,47.2,39.7,47.3),preferred='old')['id']=='old'


def test_failed_second_page_retains_old_records_and_is_partial(tmp_path,monkeypatch):
    from app import research_routes
    monkeypatch.setattr(research_routes,'save',lambda *args:None)
    monkeypatch.setattr(labour,'settings',SimpleNamespace(data_dir=tmp_path))
    path=tmp_path/'prepared/labour/rostov.json';path.parent.mkdir(parents=True)
    old=dict(key='older',category='coffee',lon=39.65,lat=47.2,modified_at='2026-10-01',observed_at='2026-10-01')
    path.write_text(json.dumps({'version':labour.VERSION,'status':'available','observed_at':'2026-10-01','rows':[old]}))
    calls=[]
    def fetch(url,*args,**kwargs):
        calls.append(url)
        if 'offset=1' in url:raise TimeoutError('provider timeout')
        return b'{}',{'observed_at':now().isoformat()}
    monkeypatch.setattr(labour,'fetch',fetch)
    def parse(body,region,role,observed):
        if role=='coffee':return [{**old,'key':'new','observed_at':observed}],200
        return [],0
    monkeypatch.setattr(labour,'parse',parse)
    p=SimpleNamespace(id='project',analysis_crs=32637,territory_geojson=mapping(box(39.6,47.15,39.7,47.25)))
    result=labour.refresh(p,'rostov')
    assert result['status']=='partial'
    rows=json.loads(path.read_text())['rows']
    assert {r['key'] for r in rows}=={'older','new'}
    assert next(r for r in rows if r['key']=='older')['observed_at']=='2026-10-01'
    assert any('offset=1' in url for url in calls)


def test_incomplete_available_cache_has_short_ttl_and_keeps_partial_label(tmp_path,monkeypatch):
    from app import research_routes
    monkeypatch.setattr(research_routes,'save',lambda *args:None)
    monkeypatch.setattr(labour,'settings',SimpleNamespace(data_dir=tmp_path))
    path=tmp_path/'prepared/labour/rostov.json';path.parent.mkdir(parents=True)
    row=dict(key='old',category='coffee',lon=39.65,lat=47.2)
    path.write_text(json.dumps({'version':labour.VERSION,'status':'available','observed_at':now().isoformat(),'rows':[row],
                               'attempts':[dict(category='coffee',status='unavailable')]}))
    monkeypatch.setattr(labour,'fetch',lambda *args,**kwargs:(_ for _ in ()).throw(AssertionError('fresh partial cache is paced')))
    p=SimpleNamespace(id='project',analysis_crs=32637,territory_geojson=mapping(box(39.6,47.15,39.7,47.25)))
    assert labour.refresh(p,'rostov')['status']=='partial'
