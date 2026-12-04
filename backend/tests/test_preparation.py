from datetime import timedelta
from types import SimpleNamespace as NS
from app import preparation as prep
from app.models import now


def row(state='queued',available=False,**kwargs):
    return NS(state=state,result={'data_available':available},**kwargs)


def test_analysis_starts_with_one_real_catalogue_without_waiting_for_all_providers():
    jobs={'population':row('completed',True),'catalogue':row('completed',True)}
    assert prep.dependencies_ready('location_analysis',jobs)
    assert not prep.dependencies_ready('business_map',jobs)
    jobs['economic_parameters']=row('partial')
    assert prep.dependencies_ready('business_map',jobs)


def test_all_failed_catalogues_release_analysis_to_explicit_nodata():
    jobs={key:row('failed') for key in prep.CATALOGUES}
    jobs['population']=row('partial')
    assert prep.dependencies_ready('location_analysis',jobs)
    jobs['alternative_overture']=row('running')
    assert not prep.dependencies_ready('location_analysis',jobs)


def test_point_revision_changes_only_point_specific_scopes():
    p=NS(revision=3);a=NS(id='point',revision=1);b=NS(id='point',revision=2)
    for layer in prep.LAYERS:
        changed=prep.phase_scope(layer,p,a)!=prep.phase_scope(layer,p,b)
        assert changed==(layer in ('browser','location_analysis'))
    assert prep.phase_scope('population',p)!=prep.phase_scope('population',NS(revision=4))


def test_source_retry_is_independent_and_bounded():
    at=now();scope={'project_revision':1}
    job=row('partial',config={'scope':scope,'retry_streak':0},updated_at=at,created_at=at)
    assert not prep.due('catalogue',job,scope,at+timedelta(minutes=4))
    assert prep.due('catalogue',job,scope,at+timedelta(minutes=5))
    job.result['status']='unsupported_scope'
    assert not prep.due('properties',job,scope,at+timedelta(hours=5))
    assert prep.due('properties',job,scope,at+timedelta(hours=6))
    job.state='cancelled'
    assert not prep.due('catalogue',job,scope,at+timedelta(days=10))
    assert prep.due('catalogue',job,{'project_revision':2},at)


def test_dependency_wait_does_not_enqueue_duplicate_work_and_queue_recovery_reuses_job():
    at=now();scope={'project_revision':1}
    for state in ('queued','running','waiting_dependency','waiting_retry'):
        job=row(state,config={'scope':scope},updated_at=at,created_at=at)
        assert not prep.due('catalogue',job,scope,at+timedelta(days=30))


def test_all_source_layers_are_independent_and_osm_uses_single_channel():
    assert len(prep.LAYERS)==18
    for layer in ('browser','catalogue','population','properties','demography','labour','construction','transit'):
        assert not prep.LAYERS[layer][3]
    assert {prep.LAYERS[k][1] for k in ('catalogue','local_environment','construction','routing')}=={'public-osm'}


def test_readiness_does_not_confuse_completed_models_with_public_prices():
    from app.data_readiness import prepared_readiness
    layers={'population':{'data_available':True,'coverage_complete':False,'year':2020},
            'catalogue':{'data_available':True,'records':10},
            'business_map':{'data_available':True,'model_categories':86},
            'economic_parameters':{'data_available':False,'categories_with_prices':0,'categories_checked':86}}
    result=prepared_readiness(layers)
    assert not result['capabilities']['compare_zones']
    rows={r['key']:r for r in result['layers']}
    assert not rows['population']['available'] and not rows['economic_parameters']['available']
    assert '0 из 86' in rows['economic_parameters']['note']
    layers['population'].update(coverage_complete=True,valid_coverage_fraction=1)
    assert prepared_readiness(layers)['capabilities']['compare_zones']


def test_demand_repair_is_throttled_and_rejects_non_project_identifiers(monkeypatch):
    from app import preparation_demand as demand
    from uuid import uuid4
    pid=str(uuid4());clock=[100]
    monkeypatch.setattr(demand.time,'monotonic',lambda:clock[0])
    assert demand.claim(pid)
    assert not demand.claim(pid)
    clock[0]+=31
    assert demand.claim(pid)
    assert not demand.claim(None) and not demand.claim('not-an-id')


def test_reprioritising_preserves_work_and_budget():
    from shapely.geometry import box,mapping
    from app.browser_sweeps import priority_queue
    territory=box(37.60,54.18,37.64,54.21)
    far=dict(kind='search',category='coffee',scope=mapping(box(37.60,54.18,37.605,54.185)),order=[1,0,0,0])
    near=dict(kind='search',category='coffee',scope=mapping(box(37.62,54.20,37.625,54.205)),order=[1,1,0,0])
    queued=priority_queue(territory,32637,[far,near],(37.622,54.202),['coffee'],10)
    assert queued[0]['order'][0]==0 and len(queued)==3
    assert queued[1]['scope']==near['scope'] and queued[2]['scope']==far['scope']
    limited=priority_queue(territory,32637,[far,near],(37.622,54.202),['coffee'],2)
    assert len(limited)==2 and limited[0]['scope']==near['scope']


def test_429_and_disconnect_defer_without_automatic_challenge_bypass(monkeypatch):
    from app import browser_sweeps as sweep
    from shapely.geometry import box,mapping
    monkeypatch.setattr(sweep,'store',lambda cp,value:setattr(cp,'value',value))
    monkeypatch.setattr(sweep,'cooldown_until',lambda *args:None)
    task=dict(kind='search',category='coffee',scope=mapping(box(37.6,54.18,37.61,54.19)),order=[0,0,0,0])
    for status,kind,automatic in ((429,'access_required',True),(None,'local_browser_disconnected',True),(403,'access_required',False),(200,'access_required',False)):
        child=NS(state='waiting_user' if kind=='access_required' else 'failed',id='child',result={'manifest':{'http_status':status}},last_error={'kind':kind})
        parent=NS(state='running',progress=0,counts={},updated_at=None,config={'interval_seconds':180})
        cp=NS(value={'current_id':'child','current_task':dict(task),'queue':[],'retried':[],'completed':0,'searches_done':0,'paused':False})
        state=sweep._advance(NS(get=lambda *args:child),parent,cp)
        assert state['paused'] is (not automatic) and len(state['queue'])==1
        if automatic:assert state['not_before'] and parent.state=='waiting_browser'


def test_independent_phases_and_inline_children_do_not_flood_notifications():
    from app.notifications import job_event
    class Session:
        def execute(self,*args):raise AssertionError('Automatic source progress belongs in its journal')
    for kind,config in (('auto_layer',{}),('collect',{'_automatic_parent_id':'phase'})):
        for state in ('completed','partial','failed','cancelled'):
            job_event(Session(),NS(kind=kind,config=config,state=state))


def test_published_inputs_make_selected_analysis_due_without_waiting_for_hour(monkeypatch):
    from app import main
    scope={'project_revision':1};at=now()
    job=row('completed',config={'scope':scope},updated_at=at,created_at=at,project_id='p')
    job.result={'result':{'analysis_id':'analysis'}}
    class Session:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def get(self,*args):return NS(manifest={})
    monkeypatch.setattr(prep,'Session',Session)
    monkeypatch.setattr(main,'analysis_dict',lambda *args,**kw:{'stale':True})
    assert prep.due('location_analysis',job,scope,at)
    monkeypatch.setattr(main,'analysis_dict',lambda *args,**kw:{'stale':False})
    assert not prep.due('location_analysis',job,scope,at)


def test_missing_population_file_repairs_without_waiting_for_weekly_ttl(monkeypatch):
    from app import population
    at=now();scope={'project_revision':1}
    job=row('completed',config={'scope':scope},updated_at=at,created_at=at)
    job.result={'dataset_id':'missing','data_available':True}
    monkeypatch.setattr(population,'load_dataset',lambda _:(_ for _ in ()).throw(OSError('missing raster')))
    assert prep.due('population',job,scope,at)
