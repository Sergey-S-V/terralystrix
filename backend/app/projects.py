from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy import select
from .models import Candidate,Premises,OwnPlace,CanonicalPlace
from .geoanalysis import check_point
from .schemas import CandidateIn

def active_candidate_clause():
    return Candidate.properties['deleted_at'].astext.is_(None)

def candidate_deleted(candidate):
    return bool((candidate.properties or {}).get('deleted_at'))

def own_network_fingerprint(session,project_id):
    import hashlib,json
    rows=session.scalars(select(Candidate).where(Candidate.project_id==project_id,Candidate.kind=='own',active_candidate_clause()).order_by(Candidate.id)).all()
    content=[{'id':c.id,'revision':c.revision,'lon':c.lon,'lat':c.lat,**{k:c.properties.get(k) for k in ('valid_from','valid_to','own_state','linked_place_id')}} for c in rows]
    return hashlib.sha256(json.dumps(content,sort_keys=True).encode()).hexdigest()

def save_candidate(session,project,values,candidate=None):
    values=CandidateIn.model_validate(values).model_dump()
    check_point(values['lon'],values['lat'],project.territory_geojson)
    if values.get('linked_place_id'):
        linked=session.get(CanonicalPlace,values['linked_place_id'])
        if linked is None or linked.project_id!=project.id:
            raise ValueError('Связанный POI не найден в этом проекте')
    from datetime import date
    for field in ('valid_from','valid_to'):
        if values.get(field): date.fromisoformat(values[field])
    if values.get('valid_from') and values.get('valid_to') and values['valid_from']>values['valid_to']:
        raise ValueError('Дата начала позже даты окончания')
    if values.get('entrance') is not None:
        entrance=values['entrance']
        if set(entrance)!={'lon','lat'}: raise ValueError('У входа нужны lon и lat')
        from .schemas import ConfirmedCoordinate
        coordinates=ConfirmedCoordinate.model_validate(entrance)
        values['entrance']=coordinates.model_dump()
        check_point(coordinates.lon,coordinates.lat,project.territory_geojson)
    if candidate is None and values.get('external_id'):
        candidate=session.scalar(select(Candidate).where(Candidate.project_id==project.id,Candidate.external_id==values['external_id']))
        if candidate:
            if candidate_deleted(candidate):candidate.properties={**candidate.properties,'deleted_at':None};candidate.revision+=1
            return candidate,False
    new=candidate is None
    candidate=candidate or Candidate(project_id=project.id,external_id=values.get('external_id') or __import__('uuid').uuid4().hex)
    if not new:
        history=candidate.properties.get('geometry_history',[])
        from .models import now
        history=history+[{'lon':candidate.lon,'lat':candidate.lat,'entrance':candidate.entrance,'revision':candidate.revision,'coordinate_source':candidate.properties.get('coordinate_source'),'changed_at':now().isoformat()}]
        if (candidate.lon,candidate.lat,candidate.entrance)!=(values['lon'],values['lat'],values.get('entrance')):
            values['coordinate_source']='manual correction; original retained in history'
        candidate.revision+=1
    else: history=[]
    candidate.name=values['name']; candidate.address=values.get('address')
    candidate.lon=values['lon']; candidate.lat=values['lat']; candidate.entrance=values.get('entrance')
    candidate.kind=values['kind']; candidate.point=from_shape(Point(candidate.lon,candidate.lat),srid=4326)
    candidate.properties={**(candidate.properties or {}),**{key:values.get(key) for key in ('notes','coordinate_source','valid_from','valid_to','own_state','linked_place_id')}}
    candidate.properties['geometry_history']=history
    from .models import now
    candidate.properties['modified_at']=now().isoformat()
    if values.get('premises'):
        premises=session.get(Premises,candidate.premises_id) if candidate.premises_id else None
        premises=premises or Premises(project_id=project.id)
        premises.fields=values['premises']; session.add(premises); session.flush()
        candidate.premises_id=premises.id
    elif not new: candidate.premises_id=None
    session.add(candidate); session.flush()
    if candidate.kind=='own':
        own=session.scalar(select(OwnPlace).where(OwnPlace.candidate_id==candidate.id)) or OwnPlace(candidate_id=candidate.id)
        own.valid_from=values.get('valid_from'); own.valid_to=values.get('valid_to'); session.add(own)
    return candidate,new

def candidate_dict(session,c):
    premises=session.get(Premises,c.premises_id) if c.premises_id else None
    fields={k:c.properties.get(k) for k in ('notes','coordinate_source','valid_from','valid_to','linked_place_id')}
    fields.update(created_at=c.created_at.isoformat(),observed_at=c.properties.get('modified_at',c.created_at.isoformat()),units={'coordinates':'EPSG:4326; longitude,latitude','rent':'RUB; rent_unit; rent_period','area':'m²'})
    return {'id':c.id,'project_id':c.project_id,'external_id':c.external_id,'name':c.name,'address':c.address,'lon':c.lon,'lat':c.lat,'entrance':c.entrance,'kind':c.kind,'premises':premises.fields if premises else None,'revision':c.revision,'status':c.status,'own_state':c.properties.get('own_state','active'),**fields}
