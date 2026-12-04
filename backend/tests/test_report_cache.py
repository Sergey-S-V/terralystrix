from datetime import timedelta
from types import SimpleNamespace
from app.models import now
from app.report_cache import catalogue_fresh, geometry_fresh, property_refresh_needed


def test_recent_download_of_old_osm_is_not_report_ready():
    manifest={'observed_at':now().isoformat(),'data_epoch':(now()-timedelta(days=10)).isoformat(),'project_revision':3}
    assert not catalogue_fresh(SimpleNamespace(manifest=manifest),3)
    manifest['data_epoch']=now().isoformat()
    assert catalogue_fresh(SimpleNamespace(manifest=manifest),3)
    assert not catalogue_fresh(SimpleNamespace(manifest=manifest),4)


def test_geometry_cache_requires_epoch_and_same_point():
    point=SimpleNamespace(lon=37.3,lat=55.6)
    cached={'lon':point.lon,'lat':point.lat,'observed_at':now().isoformat(),'manifest':{}}
    assert not geometry_fresh(cached,point)
    cached['manifest']['data_epoch']=now().isoformat()
    assert geometry_fresh(cached,point)
    cached['lon']+=.01
    assert not geometry_fresh(cached,point)


def test_healthy_property_provider_cannot_hide_stale_alternative():
    feeds=[{'source':'primary','observed_at':now().isoformat()},
           {'source':'backup','observed_at':(now()-timedelta(days=2)).isoformat()}]
    assert property_refresh_needed(feeds,['primary','backup'])
    feeds[1]['observed_at']=now().isoformat()
    assert not property_refresh_needed(feeds,['primary','backup'])
    assert property_refresh_needed(feeds,['primary','missing'])
