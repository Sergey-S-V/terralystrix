import hashlib,json,time
from pathlib import Path
from datetime import datetime,timezone
from geoalchemy2.shape import from_shape
from shapely.geometry import Point,shape,mapping
from sqlalchemy import select
from .config import settings
from .db import transaction
from .models import Project,Source,DatasetVersion,SourceObservation,CanonicalPlace,PlaceLink,FieldChoice,PlaceMerge,JobRun,JobCheckpoint,now
from .adapters import fetch,normalize_osm,parse_vkusvill,AdapterError
from .geoanalysis import multi

def checkpoint(session,job_id,step,value):
    item=session.get(JobCheckpoint,(job_id,step))
    if item: item.value=value
    else: session.add(JobCheckpoint(job_id=job_id,step=step,value=value))

def collect(job_id):
    with transaction() as session:
        job=session.get(JobRun,job_id); config=job.config
        project=session.get(Project,job.project_id); territory=shape(config.get('territory') or project.territory_geojson)
        config=dict(config); budget=config['budget']; source=config['source']
        if __import__('shutil').disk_usage(settings.data_dir).free<budget['max_bytes']*3+50*1024*1024:
            raise AdapterError('resource_limit','Недостаточно свободного места для ограниченного задания; исходники не удаляются автоматически')
        if job.cancel_requested: job.state='cancelled'; return
        job.state='running'; job.updated_at=now()
        clock=session.get(JobCheckpoint,(job_id,'budget'))
        if not clock:
            clock=JobCheckpoint(job_id=job_id,step='budget',value={'started_at':now().isoformat()}); session.add(clock)
        started_at=datetime.fromisoformat(clock.value['started_at'])
        if (now()-started_at).total_seconds()>budget['max_seconds']:
            raise AdapterError('resource_limit','Исчерпан общий бюджет времени; staging сохранён')
        previous=session.get(JobCheckpoint,(job_id,'download'))
        downloaded=dict(previous.value) if previous else None
        existing=session.get(JobCheckpoint,(job_id,'staging'))
        staged=dict(existing.value) if existing else None
    if not downloaded:
        from .extra_catalogues import PASSPORTS,saved_extract
        if source in PASSPORTS:
            body,manifest,raw=saved_extract(source,territory,budget,config)
        else:
            source_url='https://overpass-api.de/api/interpreter' if source=='osm' else 'https://vkusvill.ru/shops/'
            if config['mode']=='saved':
                raw=settings.data_dir/'raw'/('moscow-osm.json' if source=='osm' else 'vkusvill-shops.html')
                if source=='vkusvill' and not raw.exists(): raw=raw.with_name('vkusvill-shops.sanitized.html')
                if not raw.exists(): raise AdapterError('invalid_input','Пилотный файл отсутствует; используйте live загрузку')
                manifest_path=raw.with_name('moscow-osm.manifest.json' if source=='osm' else 'vkusvill-shops.manifest.json')
                if raw.name=='vkusvill-shops.sanitized.html': manifest_path=raw.with_name('vkusvill-shops.sanitized.manifest.json')
                manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
                if source=='osm':
                    from shapely.geometry import box
                    if not box(*manifest['bbox']).covers(territory):
                        raise AdapterError('invalid_input','Сохранённый OSM вырез не покрывает проект; используйте live')
                body=raw.read_bytes()
                if len(body)>budget['max_bytes']: raise AdapterError('resource_limit','Размер сохранённого файла выше бюджета')
                if hashlib.sha256(body).hexdigest()!=manifest.get('checksum'):
                    raise AdapterError('invalid_input','Checksum сохранённого входа не совпадает с manifest; опубликованный каталог сохранён')
            else:
                from .geoanalysis import projected
                if projected(territory,project.analysis_crs).area>100_000_000:
                    raise AdapterError('resource_limit','Малый Overpass канал: максимум 100 км²; для большого выреза нужен PBF')
                def charge_request():
                    with transaction() as session:
                        job=session.scalar(select(JobRun).where(JobRun.id==job_id).with_for_update())
                        if job.cancel_requested: raise AdapterError('cancelled','Запрошена отмена')
                        request_count=job.counts.get('requests',0)+1
                        if request_count>budget['max_requests']: raise AdapterError('resource_limit','Исчерпан бюджет запросов')
                        job.counts={**job.counts,'requests':request_count}; job.updated_at=now()
                form=None
                if source=='osm':
                    w,s,e,n=territory.bounds
                    form={'data':f'[out:json][timeout:25][maxsize:{budget["max_bytes"]}];nwr[~"^(shop|amenity|office|public_transport|railway|healthcare|leisure|tourism|craft)$"~"."]({s},{w},{n},{e});out center tags;'}
                remaining=max(1,budget['max_seconds']-(now()-started_at).total_seconds())
                if source=='osm':
                    from .automatic_sources import overpass
                    body,manifest=overpass(form['data'],max_bytes=budget['max_bytes'],max_seconds=remaining,on_request=charge_request,pause_seconds=budget['pause_seconds'])
                    source_url=manifest['url']
                else:body,manifest=fetch(source_url,[__import__('urllib.parse',fromlist=['urlparse']).urlparse(source_url).hostname],budget['max_bytes'],form,max_seconds=remaining,on_request=charge_request,pause_seconds=budget['pause_seconds'])
                if form: manifest['query']=form['data']
                raw=settings.data_dir/'raw'/f'{job_id}.input'
                raw.write_bytes(body)
                if source=='osm':
                    metadata=json.loads(body).get('osm3s',{})
                    manifest['data_epoch']=metadata.get('timestamp_osm_base')
            manifest.update(source_id=source,source_url=source_url,checksum=hashlib.sha256(body).hexdigest(),crs='EPSG:4326',units='longitude,latitude',license='ODbL-1.0' if source=='osm' else 'Website terms; no open-license claim',attribution='© OpenStreetMap contributors' if source=='osm' else 'ВкусВилл',real_world_completeness='unknown',observed_at=manifest.get('collected_at',manifest.get('observed_at')),coverage=project.territory_geojson,categories=list(__import__('app.categories',fromlist=['LABELS']).LABELS) if source=='osm' else ['retail'],raw_ref=str(raw.relative_to(settings.data_dir)),adapter_version='osm/2-categories1' if source=='osm' else source+'/1')
            # Public response may include unrelated session state. Store only the observed catalogue for backups.
            if source=='vkusvill':
                from .adapters import extract_vkusvill_catalogue
                catalogue=extract_vkusvill_catalogue(body)
                body=('<script>shopListItems='+json.dumps(catalogue,ensure_ascii=True)+'</script>').encode()
                if config['mode']=='saved':
                    fixture=settings.data_dir/'raw'/'vkusvill-shops.sanitized.html'
                    if not fixture.exists(): fixture.write_bytes(body)
                    fixture_manifest={**manifest,'checksum':hashlib.sha256(body).hexdigest(),'derived_from_checksum':manifest['checksum'],'content':'only structured shopListItems; no session state'}
                    fixture.with_name('vkusvill-shops.sanitized.manifest.json').write_text(json.dumps(fixture_manifest,indent=2),encoding='utf-8')
                raw=settings.data_dir/'raw'/f'{job_id}.clean.html'; raw.write_bytes(body)
                manifest['raw_ref']=str(raw.relative_to(settings.data_dir)); manifest['clean_checksum']=hashlib.sha256(body).hexdigest()
        downloaded={'raw_ref':str(raw.relative_to(settings.data_dir)),'manifest':manifest}
        manifest['adapter_config_id']=config.get('adapter_config_id')
        manifest['adapter_config_version']=config.get('adapter_config_version')
        manifest['job_id']=job_id
        manifest['project_revision']=config.get('project_revision',project.revision)
        manifest['coverage']=mapping(territory)
        if config.get('categories'):manifest['categories']=sorted(__import__('app.categories',fromlist=['source_scope']).source_scope(manifest.get('categories',[]))&set(config['categories']))
        manifest['collection_config']={key:config.get(key) for key in ('source','mode','budget','categories','territory','project_revision','analysis_crs','adapter_config_id','adapter_config_version')}
        with transaction() as session: checkpoint(session,job_id,'download',downloaded)
    body=(settings.data_dir/downloaded['raw_ref']).read_bytes()
    from .adapters import validate_records
    try:
        from .extra_catalogues import PASSPORTS,parse_extract
        records=parse_extract(body,source) if source in PASSPORTS else normalize_osm(json.loads(body)) if source=='osm' else parse_vkusvill(body)
    except (ValueError,TypeError,KeyError,AttributeError) as error:
        raise AdapterError('schema_changed','Изменена структура ответа источника: '+type(error).__name__) from error
    from .categories import enrich, source_scope
    records=[enrich(r) for r in records]
    records=validate_records(records,source)
    unique={};repeated=0
    for record in records:
        identity=record['external_id']
        if identity in unique:
            if unique[identity]!=record: raise AdapterError('schema_changed','Конфликт записей с одним исходным ID')
            repeated+=1
        unique[identity]=record
    records=list(unique.values())
    filtered=[r for r in records if territory.covers(Point(r['lon'],r['lat']))]
    if config.get('categories'):filtered=[r for r in filtered if set(r['categories'])&set(config['categories'])]
    if len(filtered)>budget['max_records']: raise AdapterError('resource_limit','Превышен бюджет записей; прежний каталог сохранён')
    if not staged:
        with transaction() as session:
            if not session.get(Source,source):
                if source in PASSPORTS:
                    session.add(Source(id=source,name=PASSPORTS[source]['name'],passport={**PASSPORTS[source],'checked_at':now().isoformat()}));session.flush()
                else:
                    session.add(Source(id=source,name='OpenStreetMap' if source=='osm' else 'ВкусВилл',passport={'terms_url':'https://www.openstreetmap.org/copyright' if source=='osm' else 'https://vkusvill.ru/','cost':'free','license':downloaded['manifest']['license'],'attribution':downloaded['manifest']['attribution'],'storage':'immutable local extracts' if source=='osm' else 'local use; review site terms before redistribution','method':'Overpass limited probe' if source=='osm' else 'public HTML / script.shopListItems','checked_at':now().isoformat()})); session.flush()
            dataset=DatasetVersion(project_id=job.project_id,source_id=source,manifest=downloaded['manifest'],coverage=from_shape(multi(territory),srid=4326))
            session.add(dataset); session.flush()
            staged={'dataset_id':dataset.id,'offset':0}; checkpoint(session,job_id,'staging',staged)
    start=time.monotonic()
    for offset in range(staged['offset'],len(filtered),100):
        with transaction() as session:
            job=session.get(JobRun,job_id)
            if job.cancel_requested:
                job.state='cancelled'; session.get(DatasetVersion,staged['dataset_id']).status='cancelled'; return
            if (now()-started_at).total_seconds()>budget['max_seconds']:
                raise AdapterError('resource_limit','Исчерпан бюджет времени; версия не опубликована')
            block=filtered[offset:offset+100]
            for record in block:
                record={**record,'observed_at':downloaded['manifest']['observed_at'],'raw_ref':downloaded['raw_ref']}
                session.add(SourceObservation(dataset_id=staged['dataset_id'],source_id=source,external_id=record['external_id'],fields=record,payload_hash=hashlib.sha256(json.dumps(record,sort_keys=True).encode()).hexdigest(),point=from_shape(Point(record['lon'],record['lat']),srid=4326)))
            checkpoint(session,job_id,'staging',{'dataset_id':staged['dataset_id'],'offset':offset+len(block)})
            job.counts={**job.counts,'records':offset+len(block),'outside':len(records)-len(filtered),'bytes':len(body),'pages':1}
            job.progress=int(90*(offset+len(block))/max(1,len(filtered))); job.updated_at=now()
        # Configurable small blocks permit cooperative cancellation and reproducible kill/recovery testing.
        time.sleep(0.015)
    with transaction() as session:
        job=session.scalar(select(JobRun).where(JobRun.id==job_id).with_for_update())
        from .entity_resolution import lock_project,reconcile_project
        lock_project(session,job.project_id)
        if job.cancel_requested: job.state='cancelled'; return
        dataset=session.get(DatasetVersion,staged['dataset_id'])
        if dataset.active:
            job.result={'dataset_id':dataset.id}; job.state='completed'; job.progress=100; return
        observations=session.scalars(select(SourceObservation).where(SourceObservation.dataset_id==dataset.id)).all()
        source_keys=[source+':'+job.project_id+':'+o.external_id for o in observations]
        places={p.source_key:p for p in session.scalars(select(CanonicalPlace).where(CanonicalPlace.source_key.in_(source_keys))).all()}
        for obs in observations:
            key=source+':'+job.project_id+':'+obs.external_id
            place=places.get(key)
            if place is None:
                place=CanonicalPlace(project_id=job.project_id,source_key=key,name=obs.fields['name'],categories=obs.fields['categories'],fields=obs.fields,point=obs.point,overrides={})
                session.add(place); places[key]=place
            else:
                fields={**obs.fields,**place.overrides}
                place.fields=obs.fields; place.name=fields['name']; place.categories=fields['categories']
                place.point=from_shape(Point(fields['lon'],fields['lat']),srid=4326)
        session.flush()
        aliases={entry.secondary_id:entry.primary_id for entry in session.scalars(select(PlaceMerge).where(PlaceMerge.active.is_(True)))}
        for obs in observations:
            place=places[source+':'+job.project_id+':'+obs.external_id]
            if place.id in aliases: place=session.get(CanonicalPlace,aliases[place.id])
            session.add(PlaceLink(place_id=place.id,observation_id=obs.id,dataset_id=dataset.id))
            session.add(FieldChoice(place_id=place.id,observation_id=obs.id,fields={k:'source' for k in obs.fields if k not in place.overrides},rule='source' if place.source_key==source+':'+job.project_id+':'+obs.external_id else 'confirmed_merge_secondary'))
        old=session.scalars(select(DatasetVersion).where(DatasetVersion.project_id==job.project_id,DatasetVersion.source_id==source,DatasetVersion.active.is_(True))).all()
        for item in old: item.active=False
        dataset.status='published'; dataset.active=True
        session.flush()
        identity=reconcile_project(session,job.project_id)
        dataset.manifest={**dataset.manifest,'records':len(observations),'pages':1,'completion':'complete_response','errors':[],'world_completeness':'unknown','parsed_records':len(records),'identical_repeated_ids':repeated,'processed_cells':[{'bbox':list(territory.bounds),'status':'complete_response','categories':dataset.manifest.get('categories',[])}],'uncompleted_categories':[],'canonical_identity':identity}
        passport=session.get(Source,source)
        passport.passport={**passport.passport,**(PASSPORTS[source] if source in PASSPORTS else {'method':'Overpass limited probe' if source=='osm' else 'public HTML / script.shopListItems','storage':'immutable local extracts' if source=='osm' else 'local use; review site terms before redistribution'}),'status':'connected; real probe verified','checked_at':now().isoformat()}
        target=settings.data_dir/'published'/f'{dataset.id}.manifest.json'
        temporary=target.with_suffix('.tmp')
        temporary.write_text(json.dumps(dataset.manifest,ensure_ascii=False,indent=2),encoding='utf-8')
        temporary.replace(target)
        job.state='completed'; job.progress=100; job.result={'dataset_id':dataset.id}; job.updated_at=now()
