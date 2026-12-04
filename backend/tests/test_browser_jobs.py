"""Isolated controls; fixture organizations are never added to pilot projects."""
from shapely.geometry import box
from app.browser_jobs import normalize_records,merge_records

def row(ident='123',**changes):
    return {'business_id':ident,'name':'SYNTHETIC CONTROL','category':'Пункт выдачи','source_url':f'https://yandex.ru/maps/org/fixture/{ident}/','lon':37.36,'lat':55.60,'coordinate_source':'schema.org Organization.geo','observed_at':'2026-10-11T00:00:00Z',**changes}

def test_spatial_ingest_requires_org_coordinates_not_map_or_house_center():
    scope=box(37.35,55.59,37.37,55.61)
    accepted,counts=normalize_records([row(),row('124',coordinate_source='viewport ll'),row('125',lon=None,lat=None),row('126',lon=37.38),row('127',source_url='https://yandex.ru/maps/house/127/'),row('128',lon=float('nan'))],scope)
    assert len(accepted)==1 and accepted[0]['external_id']=='123'
    assert accepted[0]['categories_raw']=={'shop':'outpost'}
    assert counts=={'mapped':1,'unlocated':2,'outside_scope':1,'invalid':2}
    assert accepted[0]['status_raw']=='unknown' and accepted[0]['source_updated_at'] is None

def test_provider_id_and_category_are_not_inferred_from_request():
    scope=box(37.35,55.59,37.37,55.61)
    accepted,counts=normalize_records([row(category='Store'),row('456',source_url='https://yandex.ru/maps/org/fixture/999/')],scope)
    assert len(accepted)==1 and accepted[0]['categories_raw']=={}
    assert counts['invalid']==1

def test_partial_update_preserves_unseen_organizations_and_previous_dates():
    scope=box(37.35,55.59,37.37,55.61)
    old=[{'external_id':'1','lon':37.36,'lat':55.60,'name':'OLD UNSEEN','observed_at':'2026-09-01'}, {'external_id':'2','lon':37.361,'lat':55.60,'name':'OLD MATCH'}]
    update=[{'external_id':'2','lon':37.361,'lat':55.60,'name':'NEW MATCH'}]
    result=merge_records(old,update,scope)
    assert len(result)==2 and result[0]==old[0] and result[1]['name']=='NEW MATCH'
    assert merge_records(old,[],scope)==old

def test_provider_id_repeat_does_not_double_count():
    scope=box(37.35,55.59,37.37,55.61)
    records,counts=normalize_records([row(),row()],scope)
    assert counts['mapped']==1 and len(records)==1

def test_plural_visible_category_is_a_pickup_point():
    records,_=normalize_records([row(category='Пункты выдачи')],box(37.35,55.59,37.37,55.61))
    assert records[0]['categories_raw']=={'shop':'outpost'}

def test_public_route_requires_coordinate_and_business_id_agreement():
    scope=box(37.35,55.59,37.37,55.61)
    evidence='https://yandex.com/maps/103817/moskovsky/?mode=routes&rtext=~55.60%2C37.36&ruri=~ymapsbm1%3A%2F%2Forg%3Foid%3D123'
    valid=row(coordinate_source='public UI route destination',coordinate_evidence_url=evidence)
    accepted,counts=normalize_records([valid,row('124',coordinate_source='public UI route destination',coordinate_evidence_url=evidence)],scope)
    assert len(accepted)==1 and counts['invalid']==1
    assert accepted[0]['coordinate_evidence_url']==evidence
    changed={**valid,'lon':37.361}
    assert normalize_records([changed],scope)[1]['invalid']==1
