import json
from datetime import timedelta
from app.models import now
from app.property_jobs import usable_addresses
from app.property_collectors import collect_addresses
from app.property_collectors import match_address_records
from app import automatic_sources


def test_address_cache_requires_actual_osm_epoch():
    payload={'records':[{'lon':37.3,'lat':55.6}],'observed_at':now().isoformat()}
    assert not usable_addresses(payload)
    payload['data_epoch']=(now()-timedelta(days=10)).isoformat()
    assert not usable_addresses(payload)
    payload['data_epoch']=now().isoformat()
    assert usable_addresses(payload)


def test_address_collector_preserves_provider_failover_and_epoch(monkeypatch):
    epoch=now().isoformat()
    body=json.dumps({'elements':[{'type':'node','id':1,'lon':37.3,'lat':55.6,'tags':{'addr:street':'Бианки','addr:housenumber':'3'}}]}).encode()
    meta={'observed_at':epoch,'data_epoch':epoch,'requests':2,'provider_attempts':[{'status':'rejected'},{'status':'selected'}]}
    monkeypatch.setattr(automatic_sources,'overpass',lambda *args,**kwargs:(body,meta))
    result=collect_addresses('moskovsky')
    assert result['data_epoch']==epoch and len(result['records'])==1
    assert len(result['manifest']['provider_attempts'])==2


def address(lon=37.3):
    return {'street_address':'Бианки, 3','lon':lon,'lat':55.6,'source_url':'https://www.openstreetmap.org/node/1'}


def test_listing_pin_is_preserved_when_address_agrees():
    offer={**address(37.30001),'coordinate_status':'source_pin','coordinate_source':'listing pin'}
    row=match_address_records([offer],[address()])[0]
    assert row['lon']==37.30001 and row['coordinate_source']=='listing pin'
    assert row['address_verification']=='consistent'


def test_conflicting_listing_pin_is_not_silently_replaced_by_osm():
    offer={**address(37.32),'coordinate_status':'source_pin'}
    row=match_address_records([offer],[address()])[0]
    assert row['lon'] is None and row['coordinate_status']=='conflict'
    assert row['coordinate_evidence']['separation_m']>100


def test_ambiguous_and_invalid_osm_points_cannot_assign_coordinates():
    offer={'street_address':'Бианки, 3','lon':37.4,'lat':55.6}
    assert match_address_records([offer],[address(),address(37.32)])[0]['lon'] is None
    offer={'street_address':'Бианки, 3'}
    assert match_address_records([offer],[address(float('nan'))])[0]['coordinate_status']=='unresolved'
