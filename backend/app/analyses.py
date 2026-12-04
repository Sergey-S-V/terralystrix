import hashlib,json,math
from zoneinfo import ZoneInfo
from pyproj import Transformer
from geoalchemy2.shape import from_shape,to_shape
from sqlalchemy import select,func,or_
from shapely.geometry import shape,mapping
from shapely.ops import unary_union
from .db import transaction,read_snapshot
from .models import Project,Candidate,DatasetVersion,JobRun,AnalysisRun,Zone,CanonicalPlace,PlaceMerge,AppSetting,now
from .geoanalysis import radius_zone,projected,multi
from .catalogue import active_places_query,place_dict,revision_fingerprint,usable_dataset_ids
from .projects import candidate_dict,own_network_fingerprint

ALGORITHM_VERSION='radius-routing-population-scoring-intersections-batch/14-categories1'

def advance(job_id,progress,processed):
    with transaction() as session:
        job=session.scalar(select(JobRun).where(JobRun.id==job_id).with_for_update())
        if job.cancel_requested:
            job.state='cancelled';job.updated_at=now();return False
        job.progress=progress;job.updated_at=now()
        job.counts={**job.counts,'candidates_calculated_in_attempt':processed}
        return True

def analyse(job_id):
    with transaction() as session:
        job=session.get(JobRun,job_id)
        if job.cancel_requested:job.state='cancelled';return
        job.state='running';job.updated_at=now()
        config=dict(job.config);project_id=job.project_id
    results=[];zones=[];failures=[];reused=0;graph=None;population_manifest=population_path=None;profile_snapshot=None
    if config.get('population_dataset_id'):
        from .population import load_dataset
        population_manifest,population_path=load_dataset(config['population_dataset_id'])
    routing_mode=config.get('mode','radius')
    if routing_mode!='radius':
        from .routing import graph_manifest
        graph=graph_manifest(project_id,config.get('graph_id'))
    # Input versions and selected fields share a read-only snapshot.
    # Cancellation/progress use short separate transactions.
    with read_snapshot() as session:
        project=session.get(Project,project_id)
        if config.get('profile_version_id'):
            from .models import ProfileVersion
            from .profile_routes import profile_dict
            profile=session.get(ProfileVersion,config['profile_version_id'])
            if not profile or profile.project_id!=project_id:raise ValueError('Версия профиля не найдена в проекте')
            profile_snapshot=profile_dict(profile)
        from .projects import active_candidate_clause
        candidates=session.scalars(select(Candidate).where(active_candidate_clause(),Candidate.project_id==project.id,Candidate.id.in_(config['candidate_ids']))).all()
        if len(candidates)!=len(set(config['candidate_ids'])):raise ValueError('Кандидат не найден в проекте')
        source_ids=config.get('source_ids',[])
        query=select(DatasetVersion).where(DatasetVersion.project_id==project.id,DatasetVersion.active.is_(True))
        if source_ids:query=query.where(DatasetVersion.source_id.in_(source_ids))
        datasets=session.scalars(query).all()
        usable_ids=set(usable_dataset_ids(session,project.id,source_ids or None))
        datasets=[d for d in datasets if d.id in usable_ids]
        parameters={k:sorted(set(v)) if k in ('candidate_ids','categories','source_ids') else v for k,v in config.items() if k!='request_key'}
        from .categories import SIGNATURE as category_signature
        manifest={'category_registry_signature':category_signature,'project_id':project.id,'territory':project.territory_geojson,'analysis_crs':project.analysis_crs,'project_revision':project.revision,
                  'dataset_versions':[{'id':d.id,'source_id':d.source_id,'manifest':d.manifest} for d in datasets],
                  'algorithm_version':ALGORITHM_VERSION,'profile_version':None,'graph_version':None,'parameters':config,
                  'parameters_hash':hashlib.sha256(json.dumps(parameters,sort_keys=True).encode()).hexdigest(),'created_at':now().isoformat(),
                  'manual_revision':revision_fingerprint(session,project.id,source_ids),'own_network_fingerprint':own_network_fingerprint(session,project.id),
                  'input_consistency':'PostgreSQL read-only REPEATABLE READ snapshot'}
        source_errors={};seen=set()
        for previous in session.scalars(select(JobRun).where(JobRun.project_id==project.id,JobRun.kind.in_(('collect','browser_collect'))).order_by(JobRun.created_at.desc())):
            source=previous.config.get('source')
            if source in seen or (source_ids and source not in source_ids):continue
            seen.add(source)
            if previous.state in ('failed','partial','waiting_user'):
                source_errors[source]={'state':previous.state,'error':previous.last_error,'action':'Исправьте причину в задании источника и повторите обновление. Сохранённый каталог используется с прежней датой.'}
        manifest['latest_source_errors']=source_errors
        if graph:
            manifest['graph_version']=graph['id']
            manifest['graph_manifest']={k:v for k,v in graph.items() if k!='tiles'}
        if population_manifest:manifest['population_dataset']=population_manifest
        if profile_snapshot:
            manifest['profile']=profile_snapshot;manifest['profile_version']=profile_snapshot['id']
        coverage=unary_union([to_shape(d.coverage) for d in datasets]) if datasets else None
        coverage_projected=projected(coverage,project.analysis_crs) if coverage is not None else None
        own=session.scalars(select(Candidate).where(active_candidate_clause(),Candidate.project_id==project.id,Candidate.kind=='own')).all()
        app_settings=session.get(AppSetting,'app')
        timezone=app_settings.value.get('timezone','Europe/Moscow') if app_settings else 'Europe/Moscow'
        as_of=config.get('as_of') or now().astimezone(ZoneInfo(timezone)).date().isoformat()
        # Imported projects can contain explicit null/string date values.
        # Compare only non-empty strings against the effective analysis date.
        def active_on_date(candidate):
            props=candidate.properties or {}
            start=props.get('valid_from')
            end=props.get('valid_to')
            return not (isinstance(start,str) and start and start>as_of) and not (isinstance(end,str) and end and end<as_of)
        own=[c for c in own if active_on_date(c)]
        manifest['own_network_date']=as_of
        exclude_ids={c.properties['linked_place_id'] for c in own if c.properties.get('linked_place_id')} if config.get('exclude_own') else set()
        aliases={m.secondary_id:m.primary_id for m in session.scalars(select(PlaceMerge).where(PlaceMerge.active.is_(True)))}
        exclude_ids={aliases.get(identity,identity) for identity in exclude_ids}
        projector=Transformer.from_crs(4326,project.analysis_crs,always_xy=True)
        from .categories import source_scope, matches
        source_categories=source_scope({category for d in datasets for category in d.manifest.get('categories',[])})
        for index,candidate in enumerate(sorted(candidates,key=lambda c:c.id)):
            if not advance(job_id,5+int(85*index/len(candidates)),index):return
            from .analysis_batch import fingerprint,cached,update
            snapshot=candidate_dict(session,candidate);snapshot['geometry_revision']=candidate.revision
            input_hash=fingerprint(manifest,snapshot)
            completed=cached(job_id,candidate.id,input_hash)
            if completed:
                results.append(completed);zones.append((candidate.id,shape(completed['zone']),completed['zone_kind'],completed.get('routing')))
                reused+=1
                if not update(job_id,candidate.id,candidate.name,'reused'):return
                continue
            if not update(job_id,candidate.id,candidate.name,'running'):return
            try:
                with session.begin_nested():
                    center=candidate.entrance or {'lon':candidate.lon,'lat':candidate.lat}
                    route_info=None
                    if graph:
                        from .routing import isochrone,graph_manifest
                        if graph_manifest(graph_id=graph['id'])['id']!=graph['id']:raise ValueError('Версия графа изменилась во время расчёта')
                        zone,route_info=isochrone(center,routing_mode,config['minutes'],config['walking_speed_kmh'],graph)
                    else:
                        zone=shape(config['polygon']) if config.get('polygon') else radius_zone(center['lon'],center['lat'],config['radius_m'],project.analysis_crs)
                    if not zone.is_valid or zone.geom_type not in ('Polygon','MultiPolygon') or zone.is_empty or zone.has_z:raise ValueError('Некорректный полигон зоны')
                    metric_zone=projected(zone,project.analysis_crs)
                    covered=metric_zone.intersection(coverage_projected).area/metric_zone.area if coverage_projected is not None else 0
                    query=active_places_query(project.id,source_ids,usable_ids)
                    if exclude_ids:query=query.where(CanonicalPlace.id.not_in(exclude_ids))
                    # Original polygon topology includes exact edge points; measurements use CRS.
                    places=session.scalars(query.where(func.ST_Covers(from_shape(multi(zone),srid=4326),CanonicalPlace.point)).distinct()).all() if datasets else []
                    records=[];counts={};brand_counts={};cx,cy=projector.transform(center['lon'],center['lat'])
                    from .mvp import classify_poi
                    for position,place in enumerate(places):
                        if position and position%500==0 and not advance(job_id,5+int(85*index/len(candidates)),index):return
                        record=place_dict(place)
                        if not matches(record,config['categories']):continue
                        tags=record.get('categories_raw') or record.get('rawtags') or {}
                        classified=classify_poi(record.get('name',''),tags)
                        if not matches(record,config.get('business_category')):continue
                        if config.get('brands') and classified.get('brand') not in config['brands']: continue
                        record.update(business_category=classified.get('category'),brand=classified.get('brand'),is_pickup=classified.get('is_pickup'))
                        if classified.get('brand'): brand_counts[classified['brand']]=brand_counts.get(classified['brand'],0)+1
                        x,y=projector.transform(record['lon'],record['lat'])
                        records.append({**record,'distance_m':round(math.hypot(x-cx,y-cy),2)})
                        for category in record['categories']:counts[category]=counts.get(category,0)+1
                    # Same business, brand, exclusions and zone as the counted competitors.
                    records.sort(key=lambda r:(r['distance_m'],r['id']))
                    nearest=records[0] if records else None
                    snapshot=candidate_dict(session,candidate);snapshot['geometry_revision']=candidate.revision
                    quality={'coverage_fraction':round(covered,6),'catalogue_present':bool(datasets),'world_completeness':'unknown',
                             'available_categories':sorted(source_categories),'unavailable_categories':sorted(set(config['categories'])-source_categories),
                             'zone_outside_project':not shape(project.territory_geojson).covers(zone),'status':'no_data' if not datasets else 'partial_coverage' if covered<.999 else 'available_catalogue',
                             'limitations':['Охват контура не доказывает полноту организаций в реальном мире','Неподтверждённые межисточниковые дубли могут завышать количество; проверьте сравнение каталогов'],
                             'unlinked_own_objects':sum(not c.properties.get('linked_place_id') for c in own),'source_errors':source_errors,
                             'observation_dates':sorted({r['observed_at'] for r in records if r.get('observed_at')}),
                             'coordinate_precision_counts':{precision:sum(r.get('coordinate_precision','unknown')==precision for r in records) for precision in {r.get('coordinate_precision','unknown') for r in records}},
                             'missing_fields':{key:sum(r.get(key) is None for r in records) for key in ('address','opening_hours','phone')},
                             'action':'Добавьте источник или расширьте вырез для недоступных категорий и участков; подтвердите сомнительные точки полевым обследованием.'}
                    if route_info:
                        quality['routing']=route_info
                        if route_info['graph_boundary_partial']:quality['limitations'].append('Изохрона близка к границе дорожного графа; расширьте вырез, доступность может быть усечена')
                    zone_kind='isochrone' if graph else 'polygon' if config.get('polygon') else 'radius'
                    population=None
                    if population_manifest:
                        from .population import estimate
                        population=estimate(population_manifest,population_path,zone,lambda:advance(job_id,5+int(85*index/len(candidates)),index))
                        if population is None:return
                    results.append({'candidate':snapshot,'zone':mapping(zone),'radius_m':None if graph or config.get('polygon') else config['radius_m'],
                                    'zone_kind':zone_kind,'routing':route_info,'count':len(records) if datasets and (not config['categories'] or set(config['categories'])&source_categories) else None,
                                    'category_counts':{c:counts.get(c,0) if c in source_categories else None for c in (config['categories'] or sorted(source_categories))},'brand_counts':brand_counts,
                                    'nearest_m':nearest['distance_m'] if nearest else None,'nearest_place_id':nearest['id'] if nearest else None,
                                    'distance_method':'по прямой, среди подходящих объектов внутри зоны; метрический CRS проекта; не маршрут',
                                    'found':records,'population':population,'quality':quality})
                    zones.append((candidate.id,zone,zone_kind,route_info))
                    if not update(job_id,candidate.id,candidate.name,'completed',row=results[-1],key=input_hash):return
            except Exception as error:
                from .adapters import AdapterError
                kind=error.kind if isinstance(error,AdapterError) else type(error).__name__
                message=str(error)[:500] if isinstance(error,(ValueError,AdapterError)) else 'Ошибка обработки локации. Диагностика: docker compose logs worker'
                failure={'candidate_id':candidate.id,'name':candidate.name,'kind':kind,'message':message}
                failures.append(failure)
                if not update(job_id,candidate.id,candidate.name,'failed',error=failure):return
    if profile_snapshot:
        from .scoring import score,ALGORITHM
        scores={s['candidate_id']:s for s in score(results,profile_snapshot['configuration'])}
        for row in results:
            row['scoring']=scores[row['candidate']['id']]
            if failures:row['scoring']={**row['scoring'],'status':'incomplete_batch','score':None,'rank':None}
        manifest['scoring_algorithm']=ALGORITHM
    intersections=None
    if config.get('include_intersections') and not failures:
        from .intersections import calculate,ALGORITHM
        from .population import estimate
        population_fn=(lambda zone,check:estimate(population_manifest,population_path,zone,check)) if population_manifest else None
        intersections=calculate(results,manifest['analysis_crs'],population_fn,lambda:advance(job_id,92,len(results)))
        if intersections is None:return
        manifest['intersection_algorithm']=ALGORITHM
    if population_manifest:
        from .population import load_dataset
        if load_dataset(population_manifest['id'])[0]!=population_manifest:raise ValueError('Паспорт растра изменился во время расчёта')
    with transaction() as session:
        job=session.scalar(select(JobRun).where(JobRun.id==job_id).with_for_update())
        if job.cancel_requested:job.state='cancelled';return
        analysis=AnalysisRun(project_id=project_id,manifest=manifest,result={'candidates':results,'intersections':intersections,'failed_candidates':failures,'intersections_status':'incomplete_batch' if failures and config.get('include_intersections') else 'calculated' if intersections is not None else 'not_requested'})
        session.add(analysis);session.flush()
        for candidate_id,geometry,zone_kind,route_info in zones:
            session.add(Zone(analysis_id=analysis.id,candidate_id=candidate_id,kind=zone_kind,geometry=from_shape(multi(geometry),srid=4326),parameters={'radius_m':config['radius_m'] if zone_kind=='radius' else None,'routing':route_info,'boundary_rule':'covers; include boundary'}))
        job.result={**job.result,'analysis_id':analysis.id};job.state='partial' if failures else 'completed';job.progress=100;job.updated_at=now()
        job.counts={**job.counts,'candidates_completed':len(results),'candidates_failed':len(failures),'candidates_reused':reused}
