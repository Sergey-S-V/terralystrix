"""Real collectors used by the independent preparation jobs."""
from types import SimpleNamespace
from sqlalchemy import select
from shapely.geometry import shape,Point
from . import models as m
from .db import Session
from .automatic_sources import fresh


def catalogue(parent,p,source):
    from .report_preparation import child
    with Session() as session:
        existing=session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.project_id==p.id,m.DatasetVersion.source_id==source,m.DatasetVersion.active.is_(True))).all()
    versions={'osm':'osm/2-categories1','alltheplaces':'alltheplaces/auto-2','overture':'overture/auto-2'}
    cached=[r for r in existing if fresh(r.manifest,7) and r.manifest.get('project_revision')==p.revision and (source not in versions or r.manifest.get('adapter_version')==versions[source]) and (source!='osm' or fresh(r.manifest,2,epoch=True))]
    if cached:return {'status':'fresh_cached','dataset_ids':[r.id for r in cached],'records':sum(r.manifest.get('records',0) for r in cached),'data_available':any(r.manifest.get('records',0)>0 for r in cached)}
    result=child(parent,'collect',{'source':source,'mode':'live','categories':[],'territory':p.territory_geojson,'project_revision':p.revision,'analysis_crs':p.analysis_crs,
        'budget':{'max_requests':3 if source in ('osm','vkusvill') else 100,'max_bytes':16_000_000 if source=='osm' else 50_000_000,'max_seconds':100 if source=='osm' else 90,'max_records':10000,'pause_seconds':1}})
    with Session() as session:
        record=session.get(m.JobRun,result['id']);count=(record.result.get('manifest') or {}).get('records',record.counts.get('processed',0))
    return {**result,'status':'available' if result['state']=='completed' and count else 'empty_observed' if result['state']=='completed' else 'unavailable',
            'records':count,'data_available':result['state']=='completed' and count>0,'reason':(result.get('error') or {}).get('message')}


def collect(job,p):
    from .auto_data import city_scope
    from .research_routes import latest
    layer=job.config['layer'];slug=city_scope(p)
    if layer in ('catalogue','network_catalogue','alternative_atp','alternative_overture'):
        return catalogue(job,p,{'catalogue':'osm','network_catalogue':'vkusvill','alternative_atp':'alltheplaces','alternative_overture':'overture'}[layer])
    if layer=='population':
        from .business_routes import population_snapshot
        from .population import datasets
        from .mvp_routes import overlays
        from .report_population import prepare
        population,manifest,checks=population_snapshot(p,datasets(),overlays)
        if not manifest or not shape(manifest['coverage']).covers(shape(p.territory_geojson)):
            anchor=shape(p.territory_geojson).representative_point()
            prepared=prepare(SimpleNamespace(id=p.id,lon=anchor.x,lat=anchor.y),p.analysis_crs,territory=p.territory_geojson)
            population,manifest,checked=population_snapshot(p,[prepared],overlays);checks+=checked
        if not manifest:return {'status':'unavailable','data_available':False,'checks':checks,'reason':'Растры населения не дали валидных ячеек.'}
        return {'status':'historical_model','data_available':True,'dataset_id':manifest['id'],'year':manifest['year'],'checks':checks,
                'coverage_complete':shape(manifest['coverage']).covers(shape(p.territory_geojson)),
                'valid_coverage_fraction':(population.get('summary') or {}).get('valid_coverage_fraction'),
                'grid_truncated':population.get('grid_truncated',False),'note':'Проверены валидные ячейки; год модели не изменяется при загрузке.'}
    if layer=='properties':
        from .property_jobs import candidate_sources,needs_collection,batch_budget
        from .report_preparation import child
        from .config import settings
        import json
        if not slug:return {'status':'unsupported_scope','data_available':False,'reason':'Для найденной территории пока нет проверенного адаптера объявлений. Другие слои собираются независимо; поиск поставщиков остаётся открытым пунктом аудита.','attempts':[]}
        attempts=[]
        for source in candidate_sources(slug):
            path=settings.data_dir/'prepared'/'offers'/f'{slug}-{source}-offers.json'
            try:feed=json.loads(path.read_text(encoding='utf-8'))
            except (OSError,ValueError):feed={}
            if needs_collection(feed):attempts.append({'source':source,**child(job,'property_collect',{'city':slug,'source':source,'max_cards':500,'refresh_addresses':False,'budget':batch_budget(source)})})
            else:attempts.append({'source':source,'status':'fresh_cached','offers':len(feed.get('offers',[]))})
        from .mvp_routes import _project_offers
        from .business_evidence import rental_inputs,business_today
        with Session() as session:_,meta,offers=_project_offers(p.id,session)
        rents,rejected=rental_inputs(offers,business_today())
        return {'status':'available' if rents else 'partial','data_available':bool(rents),'attempts':attempts,'records':len(offers),'usable_rent':len(rents),'rental_rejections':rejected,
                'reason':None if rents else 'Объявления проверены, но пригодной аренды с ценой и координатами нет; повтор и альтернативы сохраняются.'}
    if layer=='demography':
        from .auto_data import check_context
        result=check_context(p,slug)
        from .research_routes import prepared_context
        from .business_evidence import select_indicator,business_today
        rows=[r for c in prepared_context(p.id) if c.get('kind')=='demography' for r in c.get('rows',[])]
        region={'rostov':'Rostov','moskovsky':'Moscow'}.get(slug)
        available=bool(region and select_indicator(rows,'per_capita_income',region,business_today()))
        return {**result,'status':result['status'] if available else 'unsupported_scope' if not region else 'partial','data_available':available,
                'reason':None if available else 'Пригодный официальный доход территории ещё не получен; общий региональный поиск требует расширения адаптеров.'}
    if layer=='labour':
        from .labour_market import refresh
        result=refresh(p,slug)
        return {**result,'data_available':bool(result.get('comparable_records'))}
    if layer=='local_environment':
        from .local_environment import refresh
        result=refresh(p);return {**result,'data_available':bool(result.get('records') or result.get('retained_records'))}
    if layer=='construction':
        from .auto_data import construction
        from .construction_sources import refresh
        from .business_opportunities import future_homes
        from .business_evidence import business_today
        try:result=construction(p)
        except Exception as error:result={'status':'unavailable','reason':str(error)[:300]}
        public=refresh(p,slug)
        rows=(latest(p.id,'construction') or {}).get('data',[])+(latest(p.id,'construction_public') or {}).get('data',[])
        valid=future_homes(rows,business_today())
        return {**result,'public_sources':public,'data_available':bool(valid),'confirmed_buildings':len(valid),'observed_buildings':len(rows),
                'status':result['status'] if valid else 'partial','reason':None if valid else 'Есть только отметки или нет корпусов с подтверждёнными сроками и квартирностью. Это не отсутствие строительства.'}
    if layer=='network_conditions':
        from .business_reference_sources import refresh
        result=refresh(p);return {**result,'data_available':bool((latest(p.id,'network_conditions') or {}).get('data'))}
    if layer=='routing':
        from .automatic_routing import refresh
        from .routing_registry import entries,coverage
        result=refresh(p)
        return {**result,'data_available':any(coverage(g).covers(shape(p.territory_geojson)) for g in entries())}
    if layer=='transit':
        from .auto_transit import refresh
        from .research_routes import current_gtfs
        result=refresh(p,slug)
        valid=current_gtfs(p.id)
        return {**result,'data_available':bool(valid and valid.get('data',{}).get('stops'))}
    if layer=='browser':
        from .browser_sweeps import status,start,SweepInput,reprioritise
        previous=status(p.id)['sweep']
        if previous and previous['state'] in ('running','waiting_browser','waiting_user'):
            previous=reprioritise(p.id,job.config.get('candidate_id')) or previous
            return {'status':'plan_preserved','data_available':False,'sweep':previous,'note':'Сохраняется отдельный фоновый план; состояние доступа показано в журнале браузера.'}
        sweep=start(SweepInput(project_id=p.id,candidate_id=job.config.get('candidate_id'),cell_m=2500,request_key='automatic-plan:'+job.id))
        return {'status':'plan_preserved','data_available':False,'sweep':sweep,'note':'Браузерный план создан сразу; его результаты публикуются отдельно.'}
    if layer=='measured_footfall':
        return {'status':'no_public_provider','data_available':False,'attempts':[],
                'reason':'В программе пока нет автоматического адаптера проверенных локальных замеров. Поиск поставщиков остаётся пунктом аудита. Инфраструктура и население остаются косвенными моделями.'}
    if layer=='economic_parameters':
        from .economic_parameters import refresh
        from .mvp_routes import _project_places
        with Session() as session:places,_=_project_places(session,p.id,shape(p.territory_geojson))
        result=refresh(p,places)
        usable=sum(c['state']=='public_price_proxy' for c in result['categories'].values())
        return {'status':'available' if usable else 'partial','data_available':bool(usable),'categories_checked':len(result['categories']),'categories_with_prices':usable,
                'requests':result['requests'],'reason':None if usable else 'Сопоставимые публичные цены пока не найдены; модели используют явно отмеченные допущения.'}
    if layer=='business_map':
        from .business_routes import signature,read
        from .report_preparation import child
        sig=signature(p);cached=read(p.id,0,expanded=False)
        if not cached or cached.get('signature')!=sig:
            result=child(job,'business_opportunities',{'revision':p.revision,'signature':sig,'horizon_years':0})
            if result['state']!='completed':return {'status':'unavailable','data_available':False,**result}
            cached=read(p.id,0,expanded=False)
        money=sum(r['money_cells'] for r in cached['category_summary'].values())
        return {'status':'scenario','data_available':bool(money),'cells':len(cached['cells']),'model_categories':len(cached['profiles']),
                'note':'Сценарная карта вычислена. Это не подтверждение сбора всех экономических входов и не проверенный прогноз.'}
    if layer=='location_analysis':
        from .report_preparation import child
        from .population import datasets
        from .auto_data import population_choice
        from .schemas import AnalysisIn
        with Session() as session:
            c=session.get(m.Candidate,job.config.get('candidate_id')) if job.config.get('candidate_id') else None
        if not c or c.properties.get('deleted_at'):return {'status':'not_applicable','data_available':False,'note':'Анализ точки запускается автоматически, когда вы выберете место на карте.'}
        pop=population_choice(datasets(),shape(p.territory_geojson),(c.lon,c.lat))
        config=AnalysisIn(project_id=p.id,candidate_ids=[c.id],radius_m=500,population_dataset_id=pop['id'] if pop else None,business_category=(p.categories or ['pickup_point'])[0],request_key='preparation').model_dump()
        from .catalogue import revision_fingerprint
        with Session() as session:
            config.update(report_geometry_revision=c.revision,report_catalogue_revision=revision_fingerprint(session,p.id),
                          report_dataset_ids=sorted(session.scalars(select(m.DatasetVersion.id).where(m.DatasetVersion.project_id==p.id,m.DatasetVersion.active.is_(True))).all()))
        result=child(job,'analyse',config)
        return {**result,'status':'available' if result['state']=='completed' else 'unavailable','data_available':result['state']=='completed'}
    raise ValueError('Неизвестный этап подготовки: '+layer)
