from sqlalchemy import select,func,or_
from .models import CanonicalPlace,PlaceLink,DatasetVersion,SourceObservation,FieldChoice
from .source_quality import assess

def revision_fingerprint(session,project_id,source_ids=None):
    import hashlib,json
    rows=session.execute(active_places_query(project_id,source_ids).with_only_columns(CanonicalPlace.id,CanonicalPlace.revision).distinct().order_by(CanonicalPlace.id)).all()
    return hashlib.sha256(json.dumps([tuple(row) for row in rows]).encode()).hexdigest()

def usable_dataset_ids(session,project_id,source_ids=None):
    query=select(DatasetVersion).where(DatasetVersion.project_id==project_id,DatasetVersion.active.is_(True),DatasetVersion.status=='published')
    if source_ids: query=query.where(DatasetVersion.source_id.in_(source_ids))
    rows=[]
    for dataset in session.scalars(query):
        manifest={**(dataset.manifest or {}),'source':(dataset.manifest or {}).get('source') or dataset.source_id}
        if assess(manifest,required_fields=('source',))['quality_status']=='available': rows.append(dataset.id)
    return rows

def active_places_query(project_id,source_ids=None,dataset_ids=None):
    query=select(CanonicalPlace).join(PlaceLink,PlaceLink.place_id==CanonicalPlace.id).join(DatasetVersion,DatasetVersion.id==PlaceLink.dataset_id).where(DatasetVersion.project_id==project_id,DatasetVersion.active.is_(True))
    if source_ids: query=query.where(DatasetVersion.source_id.in_(source_ids))
    if dataset_ids is not None:
        query=query.where(DatasetVersion.id.in_(dataset_ids)) if dataset_ids else query.where(False)
    return query

def place_dict(place):
    fields={**place.fields,**place.overrides}
    provenance={**fields.get('field_sources',{}),**{key:{'source_id':'manual','rule':'manual'} for key in place.overrides}}
    from .categories import enrich
    return enrich({'id':place.id,'source_id':fields.get('primary_source_id',place.source_key.split(':',1)[0]),**fields,'field_sources':provenance,'name':fields.get('name',place.name),'categories':fields.get('categories',place.categories),'manual_fields':list(place.overrides)})

def apply_filter(query,*,category=None,source=None,search=None,max_age_days=None,status=None,marked=None,lon=None,lat=None,radius_m=None):
    # Category matching is applied to enriched rows by the paginated/scoped caller.
    # Legacy stored groups cannot answer detailed categories accurately.
    if source: query=query.where(DatasetVersion.source_id==source)
    if search: query=query.where(CanonicalPlace.name.ilike('%'+search+'%'))
    if max_age_days is not None:
        from datetime import timedelta
        from .models import now
        from sqlalchemy import cast,DateTime
        query=query.where(cast(CanonicalPlace.fields['observed_at'].astext,DateTime(timezone=True)) >= now()-timedelta(days=max_age_days))
    if status: query=query.where(func.coalesce(CanonicalPlace.fields['status_raw'].astext,'unknown')==status)
    if marked: query=query.where(CanonicalPlace.overrides['mark'].astext.is_not(None),CanonicalPlace.overrides['mark'].astext!='')
    if lon is not None and lat is not None and radius_m is not None:
        from geoalchemy2 import Geography
        from sqlalchemy import cast
        query=query.where(func.ST_DWithin(cast(CanonicalPlace.point,Geography),cast(func.ST_SetSRID(func.ST_MakePoint(lon,lat),4326),Geography),radius_m))
    return query
