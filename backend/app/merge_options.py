"""Read-only, project-scoped cards for optional human review of duplicates."""
from sqlalchemy import select,func,cast
from geoalchemy2 import Geography
from geoalchemy2.shape import to_shape
from .models import CanonicalPlace,PlaceMerge
from .catalogue import active_places_query,usable_dataset_ids,place_dict
from .entity_resolution import assess


def options(session,place,search=''):
    primary=place_dict(place);point=to_shape(place.point)
    center=cast(func.ST_SetSRID(func.ST_MakePoint(point.x,point.y),4326),Geography)
    distance=func.ST_Distance(cast(CanonicalPlace.point,Geography),center)
    merged_ids=select(PlaceMerge.secondary_id).where(PlaceMerge.active.is_(True))
    roots_with_members=select(PlaceMerge.primary_id).where(PlaceMerge.active.is_(True))
    query=active_places_query(place.project_id,dataset_ids=usable_dataset_ids(session,place.project_id)).where(
        CanonicalPlace.id!=place.id,CanonicalPlace.id.not_in(merged_ids),CanonicalPlace.id.not_in(roots_with_members),
        func.ST_DWithin(cast(CanonicalPlace.point,Geography),center,500))
    if search.strip():query=query.where(CanonicalPlace.name.icontains(search.strip(),autoescape=True))
    rows=session.execute(query.add_columns(distance.label('distance_m')).distinct().order_by(distance,CanonicalPlace.id).limit(51)).all()
    cards=[]
    for other,meters in rows[:50]:
        record=place_dict(other)
        cards.append({**record,'distance_m':round(float(meters),2),'matching':assess(primary,record,float(meters))})
    cards.sort(key=lambda r:(not r['matching']['confident'],not r['matching']['possible'],r['distance_m'],r['id']))
    members=session.scalars(select(CanonicalPlace).join(PlaceMerge,PlaceMerge.secondary_id==CanonicalPlace.id).where(PlaceMerge.primary_id==place.id,CanonicalPlace.project_id==place.project_id,PlaceMerge.active.is_(True)).order_by(CanonicalPlace.id)).all()
    return {'primary':primary,'candidates':cards,'merged':[place_dict(p) for p in members],
            'radius_m':500,'truncated':len(rows)>50,'limit':50}
