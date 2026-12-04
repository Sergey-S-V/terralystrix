from datetime import datetime,timezone,timedelta
from types import SimpleNamespace
import pytest
from app.workflow_schemas import OfferIn
from app.jobs import due_source_config

def test_schedule_bounds_busy_disabled_and_period():
    at=datetime(2026,10,10,tzinfo=timezone.utc)
    config=SimpleNamespace(enabled=True,fields={'refresh_hours':24})
    assert due_source_config(config,None,at)
    assert not due_source_config(config,SimpleNamespace(state='running',created_at=at-timedelta(days=2)),at)
    assert not due_source_config(config,SimpleNamespace(state='completed',created_at=at-timedelta(hours=23)),at)
    assert due_source_config(config,SimpleNamespace(state='failed',created_at=at-timedelta(hours=25)),at)
    config.enabled=False
    assert not due_source_config(config,None,at)

def test_offer_observation_requires_timezone_and_distinguishes_unknown_availability():
    values={'project_id':'control','offer_key':'one','source':'explicit test input','address':'test','lon':37.61,'lat':55.77,'observed_at':'2026-10-10T12:00:00Z','premises':{'rent_rub':150000,'rent_period':'month'}}
    offer=OfferIn.model_validate(values)
    assert offer.availability=='unknown'
    with pytest.raises(ValueError):OfferIn.model_validate({**values,'observed_at':'2026-10-10T12:00:00'})
