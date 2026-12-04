from datetime import timedelta
from types import SimpleNamespace
from app.models import now
from app.automatic_retry import needs_retry,retry_interval,reusable


def job(layers,state='partial',streak=0):
    return SimpleNamespace(state=state,result={'layers':layers},updated_at=now()-timedelta(minutes=40),created_at=now()-timedelta(hours=1),
        config={'project_revision':1,'candidate_id':'point','candidate_revision':2,'automatic_retry_streak':streak})


def test_inaccessible_closed_measurements_do_not_trigger_endless_refresh():
    row=job({'measured_footfall':{'status':'unavailable'},'browser':{'status':'unavailable'},'population':{'status':'historical_model'}})
    assert not needs_retry(row) and retry_interval(row)==timedelta(hours=6)


def test_nested_provider_outage_retries_without_manual_action():
    row=job({'demography':{'status':'historical_aggregate','automatic_table_refresh':[{'status':'retained_previous','attempts':[{'status':'unavailable'}]}]}})
    assert needs_retry(row) and retry_interval(row)==timedelta(minutes=30)
    assert not reusable(row,1,'point',2,now())
    row.config['automatic_retry_streak']=3
    assert retry_interval(row)==timedelta(hours=4)
    assert reusable(row,1,'point',2,now())


def test_new_point_or_revision_invalidates_successful_preparation():
    row=job({'catalogue':{'status':'fresh_cached'}},'completed')
    assert reusable(row,1,'point',2,now())
    assert not reusable(row,1,'point',3,now())
    assert not reusable(row,1,'other',2,now())
    assert not reusable(row,2,'point',2,now())


def test_failed_parent_retries_and_backoff_is_bounded():
    row=job({},'failed',99)
    assert needs_retry(row) and retry_interval(row)==timedelta(hours=6)
