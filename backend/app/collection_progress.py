"""One journal of source tasks, blockers and service heartbeats."""
from datetime import datetime
from fastapi import APIRouter,HTTPException
from sqlalchemy import select
from .db import Session,transaction
from . import models as m
router=APIRouter(prefix='/api/collection-progress',tags=['Collection progress'])
NAMES={'catalogue':'Каталог организаций','properties':'Объявления и цены','population':'Население GHSL','demography':'Официальная демография','construction':'Новое строительство','transit':'Транспорт и расписания','browser':'Яндекс · все категории','measured_footfall':'Измеренная проходимость'}
NAMES.update(network_catalogue='Прямой каталог сети · ВкусВилл',labour='Зарплаты по профессиям · Работа России',local_environment='Дома, входы и пешеходные ограничения · OSM',network_conditions='Публичные условия сетей ПВЗ')
NAMES.update(alternative_atp='AllThePlaces · дополнительный каталог',alternative_overture='Overture · дополнительный каталог',economic_parameters='Публичные экономические параметры · все категории',business_map='Автоматическая карта экономики',location_analysis='Автоматический анализ выбранного места',routing='Дороги и пешая доступность')
NAMES['alternative_catalogues']='Дополнительные каталоги · Overture и AllThePlaces'
NAMES['routing']='Дороги и пешая доступность · OSM / Valhalla'
SOURCES={'yandex-realty-rostov':'Яндекс Недвижимость · Ростов','osm':'OpenStreetMap','yandex_browser':'Яндекс Карты','donmt':'Дон-МТ','centrkom':'Центр коммерческой недвижимости','rbn':'РБН','cian':'Циан','domclick':'Домклик','avito':'Авито','vkusvill':'ВкусВилл','overture':'Overture','alltheplaces':'AllThePlaces'}
def heartbeat():
    with transaction() as session:
        row=session.get(m.AppSetting,'worker_heartbeat');value={'last_seen':m.now().isoformat()}
        if row:row.value=value
        else:session.add(m.AppSetting(key='worker_heartbeat',value=value))
def online(value,seconds=120):
    try:return (m.now()-datetime.fromisoformat(value['last_seen'].replace('Z','+00:00'))).total_seconds()<seconds
    except (KeyError,TypeError,ValueError):return False
@router.get('')
def progress(project_id:str|None=None):
    with Session() as session:
        helper=session.get(m.AppSetting,'local_browser_helper');worker=session.get(m.AppSetting,'worker_heartbeat')
        services={'worker':{'online':online(worker.value if worker else {}),'last_seen':(worker.value if worker else {}).get('last_seen')},'browser':{'online':online(helper.value if helper else {},90),'last_seen':(helper.value if helper else {}).get('last_seen')}}
        if not project_id:return {'project_id':None,'services':services,'sources':[],'overall':None,'reason':'Выберите или создайте рабочую зону: без неё задания сбора не создаются.'}
        p=session.get(m.Project,project_id)
        if not p or p.archived:raise HTTPException(404,'Рабочая зона не найдена')
        jobs=list(session.scalars(select(m.JobRun).where(m.JobRun.project_id==project_id).order_by(m.JobRun.created_at.desc()).limit(200)))
        automatic=session.scalar(select(m.JobRun).where(m.JobRun.project_id==project_id,m.JobRun.kind=='auto_data').order_by(m.JobRun.created_at.desc()).limit(1))
        layers=(automatic.result or {}).get('layers',{}) if automatic else {}
        if automatic and automatic.config.get('preparation_version'):
            names={k:v for k,v in NAMES.items() if k!='alternative_catalogues'}
        else:names=NAMES
        from .automatic_routing import preparation
        routing=preparation(project_id)
        if routing and 'routing' not in layers:layers={**layers,'routing':routing}
        rows=[{'id':'layer:'+key,'name':name,'state':(layers.get(key) or {}).get('status',(layers.get(key) or {}).get('state','not_started')),'progress':(layers.get(key) or {}).get('progress'),'kind':'layer','details':layers.get(key) or {},'counts':{k:v for k,v in (layers.get(key) or {}).items() if type(v) in (int,float) and k in ('records','usable_rent','confirmed_buildings','observed_buildings','categories_checked','categories_with_prices','requests','cells','model_categories')},'job_id':(layers.get(key) or {}).get('job_id'),'retry_at':(layers.get(key) or {}).get('retry_at'),'error':(layers.get(key) or {}).get('reason')} for key,name in names.items()]
        seen=set()
        for j in jobs:
            if j.kind not in ('collect','property_collect','browser_collect','browser_sweep','report_prepare','business_opportunities'):continue
            source=j.config.get('source') or ('yandex_browser' if j.kind.startswith('browser') else j.kind)
            category=j.config.get('category') if j.kind=='browser_collect' else None
            identity=j.kind+':'+str(source)+':'+str(category or '')
            if identity in seen:continue
            seen.add(identity)
            name='Карта экономики бизнеса' if j.kind=='business_opportunities' else 'Яндекс · общий обход' if j.kind=='browser_sweep' else 'Подготовка PDF' if j.kind=='report_prepare' else SOURCES.get(source,SOURCES.get(str(source).split('-')[0],str(source)))
            if category:
                from .browser_jobs import CATEGORIES
                name+=' · '+CATEGORIES.get(category,category)
            manifest=j.result.get('manifest') or {}
            if j.kind=='property_collect' and j.result.get('feeds'):
                manifest=j.result['feeds'][0].get('manifest',manifest)
            details={k:manifest.get(k) for k in ('http_status','observed_at','retry_after_seconds') if manifest.get(k) is not None}
            if j.kind=='property_collect':
                details.update(continuing=bool(manifest.get('next_cursor')),catalogue_complete=manifest.get('catalogue_complete'),note='Обход следующих страниц продолжается автоматически; процент относится к текущей порции.' if manifest.get('next_cursor') else 'Доступные страницы пройдены; полнота рынка неизвестна.' if manifest.get('catalogue_complete') else 'Полнота обхода не подтверждена.')
                details.update({k:manifest[k] for k in ('current_section','next_section','section_page','section_pages','completed_sections','remaining_sections','pagination_capped_sections') if k in manifest})
                if manifest.get('coverage_note'):details['note']=manifest['coverage_note']
            error=(j.last_error or {}).get('message')
            if not error and manifest.get('errors'):error=' · '.join(str(e.get('message') or e.get('error') or e.get('kind')) for e in manifest['errors'])[:500]
            limit=(j.config.get('budget') or {}).get('requests')
            used=(manifest.get('network') or {}).get('requests')
            if not error and j.state=='partial' and limit and used is not None and used>=limit:details['batch_note']='Порция сохранена. Следующие страницы будут загружены автоматически.' if j.kind=='property_collect' and manifest.get('next_cursor') else 'Достигнут лимит этапа. Подробности сохранены в задании.'
            if j.kind=='browser_sweep':
                cp=session.get(m.JobCheckpoint,(j.id,'browser_sweep'))
                if cp:details={k:cp.value.get(k) for k in ('completed','started','searches_done','current_id','not_before','paused','reason')};details['remaining']=len(cp.value.get('queue',[]))
            counts={**j.counts,**{k:v for k,v in j.result.items() if k in ('found','mapped','records','offers','unresolved','unlocated','cached_searches') and isinstance(v,(int,float))}}
            if j.kind=='property_collect':
                import json
                from .config import settings
                from .auto_data import city_scope
                path=settings.data_dir/'prepared'/'offers'/f'{city_scope(p)}-{source}-offers.json'
                if path.is_file() and path.stat().st_size<10_000_000:
                    try:
                        feed=json.loads(path.read_text(encoding='utf-8'));offers=feed.get('offers',[])
                        counts.update(current_offers=len(offers),current_mapped=sum(r.get('lon') is not None and r.get('lat') is not None for r in offers))
                        current_manifest=feed.get('manifest',{})
                        details['continuing']=bool(current_manifest.get('next_cursor'))
                        details.update({k:current_manifest[k] for k in ('current_section','next_section','section_page','section_pages','completed_sections','remaining_sections','pagination_capped_sections') if k in current_manifest})
                        if current_manifest.get('coverage_note'):details['note']=current_manifest['coverage_note']
                    except (ValueError,OSError,TypeError):pass
                if j.state=='running':
                    cp=session.get(m.JobCheckpoint,(j.id,'property_progress'))
                    if cp:details.update({k:cp.value[k] for k in ('current_section','section_page','section_pages','completed_sections','remaining_sections') if k in cp.value})
            if used is not None:counts['requests']=used
            rows.append({'id':identity,'name':name,'state':j.state,'progress':j.progress,'job_id':j.id,'kind':j.kind,'counts':counts,'details':details,'error':error,'updated_at':j.updated_at.isoformat(),'retry_at':(j.last_error or {}).get('retry_at')})
        active=list(session.scalars(select(m.JobRun).where(m.JobRun.project_id==project_id,m.JobRun.state.in_(('queued','running','waiting_browser','waiting_retry','waiting_dependency','finalizing')))))
        reason=''
        if active and not services['worker']['online']:reason='Worker не подтвердил работу. Сборы могут оставаться в очереди; запустите Bestplaces штатным launcher и проверьте состояние worker.'
        elif any(j.state=='waiting_browser' for j in active) and not services['browser']['online']:reason='Браузерный помощник подключается автоматически. После подключения он заберёт сохранённые задания.'
        elif not jobs:reason='План восстанавливается на сервере; запуск не зависит от открытой вкладки.'
        from .data_readiness import readiness,prepared_readiness
        available=prepared_readiness(layers) if automatic and automatic.config.get('preparation_version') else readiness(p,session)
        return {'readiness':available,'project_id':project_id,'services':services,'sources':rows,'overall':{'id':automatic.id,'state':automatic.state,'progress':automatic.progress} if automatic else None,'active_jobs':len(active),'reason':reason,'updated_at':m.now().isoformat(),'note':'Проценты показывают выполнение заданий, а не полноту организаций в реальном мире. Сохранённые данные и дата источника учитываются отдельно.'}
