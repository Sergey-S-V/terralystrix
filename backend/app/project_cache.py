"""Reuse retained source observations by geographic coverage, never old decisions."""
import copy,json,logging
from pathlib import Path
from sqlalchemy import select
from shapely.geometry import shape,Point
from geoalchemy2.shape import to_shape,from_shape
from . import models as m
from .geoanalysis import multi
from .config import settings

def reuse(session,project):
    territory=shape(project.territory_geojson)
    existing=set(session.scalars(select(m.DatasetVersion.source_id).where(m.DatasetVersion.project_id==project.id,m.DatasetVersion.active.is_(True))))
    candidates=session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.project_id!=project.id,m.DatasetVersion.status=='published',m.DatasetVersion.active.is_(True),m.DatasetVersion.coverage.ST_Intersects(project.territory)).order_by(m.DatasetVersion.created_at.desc())).all()
    selected={}
    for d in candidates:
        if d.source_id in existing or (d.manifest or {}).get('cache_origin_dataset_id'):continue
        cover=to_shape(d.coverage)
        # Only a source covering the complete new territory prevents re-collection.
        if not cover.covers(territory):continue
        selected.setdefault(d.source_id,d)
    copied=0;versions=[]
    for source,d in selected.items():
        observations=session.scalars(select(m.SourceObservation).where(m.SourceObservation.dataset_id==d.id,m.SourceObservation.point.ST_CoveredBy(project.territory)).limit(50001)).all()
        if len(observations)>50000:continue
        manifest=copy.deepcopy(d.manifest);manifest.update(cache_origin_dataset_id=d.id,cache_origin_project_id=d.project_id,project_revision=project.revision,records=len(observations),reused_from_retained_data=True)
        new=m.DatasetVersion(project_id=project.id,source_id=source,status='published',active=True,manifest=manifest,coverage=from_shape(multi(territory),srid=4326))
        session.add(new);session.flush()
        pairs=[]
        for obs in observations:
            fields=copy.deepcopy(obs.fields)
            o=m.SourceObservation(dataset_id=new.id,source_id=source,external_id=obs.external_id,fields=fields,payload_hash=obs.payload_hash,point=obs.point)
            place=m.CanonicalPlace(project_id=project.id,source_key=f'{source}:{project.id}:{obs.external_id}',name=fields.get('name') or 'Объект без названия',categories=fields.get('categories',[]),fields=fields,point=obs.point,overrides={})
            session.add_all([o,place]);pairs.append((o,place))
        session.flush()
        session.add_all([m.PlaceLink(place_id=p.id,observation_id=o.id,dataset_id=new.id) for o,p in pairs])
        copied+=len(pairs);versions.append(new.id)
    if versions:
        session.flush()
        from .entity_resolution import reconcile_project
        reconcile_project(session,project.id)
    return {'dataset_ids':versions,'observations':copied}

def research_cache(session,project):
    """Copy immutable research snapshots when the original geographic scope covers it."""
    root=settings.data_dir/'prepared'/'research'
    target=root/project.id
    if target.exists():return
    donors=session.scalars(select(m.Project).where(m.Project.id!=project.id,m.Project.city==project.city,m.Project.territory.ST_Covers(project.territory)).order_by(m.Project.created_at.desc())).all()
    for donor in donors:
        source=root/donor.id
        if not source.is_dir():continue
        for path in source.glob('*/*.json'):
            try:
                data=json.loads(path.read_text(encoding='utf-8'))
                if data.get('kind') not in ('demography','construction','construction_public','gtfs','local_environment','labour','network_conditions'):continue
                data={**data,'project_id':project.id,'cache_origin_project_id':donor.id}
                if data['kind'].startswith('construction') and isinstance(data.get('data'),list):
                    data['data']=[r for r in data['data'] if isinstance(r,dict) and r.get('lon') is not None and r.get('lat') is not None and shape(project.territory_geojson).covers(Point(r['lon'],r['lat']))]
                from .shared_storage import directory
                destination=target/path.relative_to(source);directory(destination.parent)
                destination.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
            except (OSError,ValueError,TypeError):logging.getLogger(__name__).warning('research_cache_rejected file=%s',path.name)
        if target.exists():break
