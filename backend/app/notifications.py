from sqlalchemy import select,func,case
from sqlalchemy.dialects.postgresql import insert
from .models import LocalNotification,uid,now

def emit(session,project_id,event_key,payload):
    session.execute(insert(LocalNotification).values(id=uid(),created_at=now(),project_id=project_id,event_key=event_key,payload=payload).on_conflict_do_nothing(index_elements=['event_key']))

BACKGROUND={'property_collect','browser_collect','browser_sweep','auto_data'}
NAMES={'collect':'Сбор данных','analyse':'Анализ','import':'Импорт','source_compare':'Сравнение источников','route_matrix':'Матрица времени','catalogue_changes':'Изменения каталога','property_collect':'Сбор объявлений','browser_collect':'Сбор организаций','browser_sweep':'Обход категорий','auto_data':'Проверка источников','report_prepare':'Подготовка PDF','business_opportunities':'Карта экономики бизнеса'}


def background_key(job):
    source=str(job.config.get('source') or job.kind)[:80]
    return f'background:{job.project_id}:{job.kind}:{source}'


def grouped_event(session,project_id,event_key,payload):
    """Atomic repeat count. Identical repeats do not make a read notice unread again."""
    payload={**payload,'last_seen':now().isoformat(),'occurrences':1}
    incoming=insert(LocalNotification).values(id=uid(),created_at=now(),project_id=project_id,event_key=event_key,payload=payload)
    combined=incoming.excluded.payload.op('||')(func.jsonb_build_object('occurrences',func.coalesce(LocalNotification.payload['occurrences'].as_integer(),1)+1))
    session.execute(incoming.on_conflict_do_update(index_elements=['event_key'],set_={
        'payload':combined,'created_at':now(),
        'read_at':case((LocalNotification.payload['state'].as_string()!=payload['state'],None),else_=LocalNotification.read_at)}))

def job_event(session,job):
    if job.state not in ('completed','failed','partial','waiting_user','cancelled'):return
    if job.kind=='backup':return
    # Independent automatic phases have a persistent source journal. Avoid
    # producing dozens of generic notices at every automatic refresh.
    if job.kind=='auto_layer' or job.config.get('_automatic_parent_id'):return
    states={'completed':'завершён','failed':'ошибка','partial':'частичный результат','waiting_user':'нужно действие','cancelled':'отменён'}
    payload={'kind':'job','job_kind':job.kind,'job_id':job.id,'state':job.state,'title':NAMES.get(job.kind,'Задание')+' · '+states[job.state],
             'message':(job.last_error or {}).get('message'),'analysis_id':job.result.get('analysis_id'),'action_required':job.state=='waiting_user'}
    if job.kind=='business_opportunities':
        if job.state=='cancelled':return
        horizon=job.config.get('horizon_years',0)
        payload.update(horizon_years=horizon,automatic_update=True)
        grouped_event(session,job.project_id,f'business-map:{job.project_id}:{horizon}',payload)
        return
    if job.kind in BACKGROUND:
        key=background_key(job)
        if job.state=='cancelled':return
        if job.state in ('completed','partial') and not job.last_error:
            old=session.scalar(select(LocalNotification).where(LocalNotification.event_key==key))
            if not old or old.payload.get('state') in ('completed','partial'):return
            payload.update(title=NAMES[job.kind]+' · источник снова доступен',message='Фоновая проверка получила результат. Полнота данных показана отдельно в готовности оценки.')
        elif job.state!='waiting_user':
            payload.update(title=NAMES[job.kind]+' · ограничение источника',
                message=(payload['message'] or 'Часть входов недоступна.')+' Фоновая проверка повторит запрос или попробует другой источник. Вводить данные вручную не требуется.')
        else:payload['message']=(payload['message'] or 'Источник ограничил доступ.')+' Требуется действие в браузерном помощнике; остальные источники продолжают работать.'
        grouped_event(session,job.project_id,key,payload)
    else:emit(session,job.project_id,'job:'+job.id+':'+job.state,payload)

def stale_event(session,project_id):
    from .models import AnalysisRun
    latest=session.scalar(select(AnalysisRun).where(AnalysisRun.project_id==project_id).order_by(AnalysisRun.created_at.desc()).limit(1))
    if latest:emit(session,project_id,'stale:'+latest.id,{'kind':'stale_analysis','analysis_id':latest.id,'title':'Последний расчёт устарел','message':'Входы изменились. Прежний снимок сохранён; новый расчёт создаст отдельный результат.'})
