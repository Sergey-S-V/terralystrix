from types import SimpleNamespace
from shapely.geometry import mapping,box
from app.report_estimates import derive
from app.notifications import job_event,background_key


def test_scenario_report_does_not_invent_spatial_checks_or_fiscal_shares():
    data=dict(calculation={'population':{'people':1000,'year':2020}},objects=[],population_grid={'features':[{'geometry':mapping(box(39.6,47.2,39.601,47.201)),'properties':{'people':100}}]},
              context=[{'kind':'demography','region':'Rostov','rows':[{'key':'per_capita_income','value':50000,'period':'2025'}]}])
    result=derive(data)
    assert result['average_check_rub']>0
    cell=data['mobile_analytics']['cells'][0]
    assert not set(cell)&{'average_check_rub','receipt_shares','revenue_shares','interests'}
    assert 'category_supply_shares' in cell


def test_background_notice_group_does_not_depend_on_job_or_category():
    base=dict(project_id='p',kind='browser_collect',config={'source':'yandex_browser','category':'food'})
    a=SimpleNamespace(**base,id='one');b=SimpleNamespace(**{**base,'config':{'source':'yandex_browser','category':'health'}},id='two')
    assert background_key(a)==background_key(b)
    b.config['source']='osm';assert background_key(a)!=background_key(b)


def test_automatic_business_recalculations_share_a_notice_per_horizon(monkeypatch):
    from app import notifications
    calls=[]
    monkeypatch.setattr(notifications,'grouped_event',lambda session,pid,key,payload:calls.append(key))
    base=dict(project_id='p',kind='business_opportunities',state='completed',last_error=None,result={})
    for ident,horizon in [('one',0),('two',0),('three',1)]:
        notifications.job_event(None,SimpleNamespace(**base,id=ident,config={'horizon_years':horizon}))
    assert calls[0]==calls[1] and calls[1]!=calls[2]


def test_successful_background_chunks_are_not_notifications():
    class Session:
        def scalar(self,*args):return None
        def execute(self,*args):raise AssertionError('Successful chunks must not emit notices')
    for kind in ('property_collect','browser_collect','browser_sweep','auto_data'):
        job_event(Session(),SimpleNamespace(id='j',project_id='p',kind=kind,state='completed',config={},last_error=None,result={}))


def test_empty_storage_bootstraps_statistical_region(monkeypatch,tmp_path):
    from app import auto_data,research_routes,statistics_refresh,household_statistics,adapters
    monkeypatch.setattr(research_routes,'prepared_context',lambda _:[])
    calls=[]
    monkeypatch.setattr(statistics_refresh,'refresh',lambda region:calls.append(region) or {'status':'unavailable'})
    monkeypatch.setattr(household_statistics,'refresh',lambda region:{'status':'unavailable'})
    monkeypatch.setattr(adapters,'fetch',lambda *a,**kw:(_ for _ in ()).throw(ValueError('SYNTHETIC offline')))
    result=auto_data.check_context(SimpleNamespace(id='p'),'rostov')
    assert calls==['Rostov'] and result['status']=='unavailable'
