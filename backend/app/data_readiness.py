"""Availability of evidence is separate from completion of collection jobs."""
from datetime import datetime
from shapely.geometry import shape


def prepared_readiness(layers):
    """Use collector validation, never redo expensive GIS on each progress poll."""
    specs=[('catalogue','Конкуренция',None),('population','Население','population'),
           ('rent','Аренда','properties'),('income','Региональный доход','demography'),
           ('footfall','Измеренная проходимость','measured_footfall'),('construction','Будущее жильё','construction'),
           ('transit','Расписания','transit'),('labour','Зарплаты по профессиям','labour'),
           ('local_environment','Дома, входы и барьеры','local_environment'),
           ('network_conditions','Публичные условия ПВЗ','network_conditions'),('routing','Дороги и пешая доступность','routing'),
           ('economic_parameters','Публичные цены по категориям','economic_parameters')]
    rows=[]
    catalogues=[layers.get(k,{}) for k in ('catalogue','network_catalogue','alternative_atp','alternative_overture')]
    for key,label,source in specs:
        value=layers.get(source,{}) if source else {}
        available=any(r.get('data_available') is True for r in catalogues) if key=='catalogue' else value.get('data_available') is True
        if key=='population':available=available and value.get('coverage_complete') is True and type(value.get('valid_coverage_fraction')) in (int,float) and value['valid_coverage_fraction']>=.6 and not value.get('grid_truncated')
        count=sum(r.get('records',0) for r in catalogues) if key=='catalogue' else value.get('usable_rent') if key=='rent' else value.get('confirmed_buildings') if key=='construction' else value.get('categories_with_prices') if key=='economic_parameters' else value.get('records')
        note=value.get('reason') or value.get('note') or ('Вход проверен сборщиком; выполнение задачи не подтверждает полноту источника.' if available else 'Сбор запланирован на сервере. Состояние и следующий повтор показаны ниже.')
        if key=='catalogue':note='Записи источников до объединения дублей; полнота реального мира неизвестна.'
        if key=='population' and available:note=f"Модель {value.get('year')} года. Проверены валидные ячейки и геометрическое покрытие; отдельные участки NoData всё ещё возможны."
        if key=='economic_parameters':note=f"Пригодные публичные цены: {value.get('categories_with_prices',0)} из {value.get('categories_checked',86)} категорий. Остальные денежные расчёты остаются допущениями."
        rows.append(dict(key=key,label=label,available=available,count=count,note=note))
    ready={r['key']:r['available'] for r in rows};compare=ready['catalogue'] and ready['population']
    return dict(summary='Можно сравнивать зоны по модели' if compare else 'Исходные данные готовятся автоматически',
                capabilities=dict(compare_zones=compare,business_economics='scenario' if compare else 'insufficient',measured_footfall=ready['footfall'],pdf_regional_basis=ready['population'] and ready['income']),
                layers=rows,manual_input_required=False,note='Готовность основана на проверках сборщиков. Отсутствие пригодных данных не считается отсутствием спроса, конкурентов или строительства.')


def readiness(project,session):
    from .mvp_routes import _project_places,_project_offers
    from .population import datasets
    from .auto_data import population_choice
    from .research_routes import prepared_context,latest,current_gtfs
    from .auto_data import city_scope
    from .business_evidence import business_today,select_indicator
    from .business_opportunities import future_homes
    from .models import now
    territory=shape(project.territory_geojson)
    places,incomplete=_project_places(session,project.id,territory)
    _,metadata,offers=_project_offers(project.id,session)
    from .business_routes import population_snapshot
    from .mvp_routes import overlays
    _,manifest,_=population_snapshot(project,datasets(),overlays)
    contexts=prepared_context(project.id)
    statistical_rows=[r for c in contexts if c.get('kind')=='demography' for r in c.get('rows',[])]
    imported=latest(project.id,'demography')
    if imported and isinstance(imported.get('data'),list):statistical_rows+=imported['data']
    region={'rostov':'Rostov','moskovsky':'Moscow'}.get(city_scope(project))
    income=select_indicator(statistical_rows,'per_capita_income',region,business_today())
    economic=[r for key in ('average_wage','consumer_expenditure') if (r:=select_indicator(statistical_rows,key,region,business_today()))]
    labour=(latest(project.id,'labour') or {}).get('data',[])
    from .automatic_sources import fresh
    labour=[r for r in labour if fresh({'observed_at':r.get('modified_at')},90)]
    environment=(latest(project.id,'local_environment') or {}).get('data',[])
    networks=(latest(project.id,'network_conditions') or {}).get('data',[])
    flow=latest(project.id,'footfall');measured=[]
    for r in (flow or {}).get('data',[]):
        try:
            age=(now().date()-datetime.fromisoformat(str(r['end']).replace('Z','+00:00')).date()).days
            if 0<=age<=30:measured.append(r)
        except (ValueError,KeyError,TypeError):continue
    construction=[r for c in contexts if c.get('kind')=='construction' for r in c.get('rows',[])]
    for kind in ('construction','construction_public'):
        construction+=(latest(project.id,kind) or {}).get('data',[])
    homes=future_homes(construction,now().date())
    from .business_evidence import rental_inputs
    rents,rental_rejections=rental_inputs(offers,business_today())
    rows=[dict(key='catalogue',label='Конкуренция',available=bool(places),count=len(places),
               note='Каталог неполон' if incomplete else 'Можно сравнивать найденные организации; полнота реального мира неизвестна'),
          dict(key='population',label='Население',available=bool(manifest),count=None,
               note=f"Модель {manifest['year']} года; покрытие и NoData проверяются в расчёте" if manifest else 'Подходящий слой ещё не получен'),
          dict(key='rent',label='Аренда',available=bool(rents),count=len(rents),note='Свежие объявления с месячной ценой; снятые и устаревшие исключены. Фактическая доступность и пригодность помещения не подтверждены.'),
          dict(key='income',label='Региональный доход',available=bool(income),count=None,note='Исходные периоды сохранены; это не доход конкретного квартала'),
          dict(key='footfall',label='Измеренная проходимость',available=bool(measured),count=len(measured),note='Окна наблюдений, не постоянный поток' if measured else 'Прямых замеров нет; инфраструктура даёт только косвенный показатель'),
          dict(key='construction',label='Будущее жильё',available=bool(homes),count=len(homes),note='Только корпуса с подтверждёнными квартирностью и сроком' if homes else 'Подтверждённых будущих квартир нет в данных; это не означает отсутствие строительства'),
          dict(key='transit',label='Расписания',available=bool(current_gtfs(project.id)),count=None,note='Календарь маршрутов проверяется автоматически')]
    rows.extend([
        dict(key='labour',label='Зарплаты по профессиям',available=bool(labour),count=len(labour),note=f'Работа России: собрано {len(labour)} предложений, {sum(r.get("comparable") is True for r in labour)} с пригодными профессией и границами суммы. Медиана требует 3 вакансии минимум 2 работодателей. Это не фактические выплаты.'),
        dict(key='economic_statistics',label='Зарплата и расходы региона',available=bool(economic),count=len(economic),note='Официальные агрегаты с исходным периодом; не расходы жителей конкретного квартала.'),
        dict(key='local_environment',label='Дома, входы и барьеры',available=bool(environment),count=len(environment),note='Частичное покрытие OSM. Известные квартиры не считаются фактическими жителями. Барьеры показывают ограничение радиуса по прямой.'),
        dict(key='network_conditions',label='Публичные условия ПВЗ',available=bool(networks),count=len(networks),note='Страницы сетей с датой получения. Условные ставки «до X%» не подставляются в расчёт как гарантированный тариф.')])
    from .routing_registry import entries,coverage
    from .automatic_routing import preparation
    roads=[r for r in entries() if coverage(r).covers(territory)]
    pending=preparation(project.id)
    rows.append(dict(key='routing',label='Дороги и пешая доступность',available=bool(roads),count=len(roads),
        note='Граф подготовлен; движок и границы проверяются перед каждым расчётом.' if roads else pending.get('note','Граф будет подготовлен автоматически по рабочей зоне.')))
    can_compare=bool(places and manifest)
    return dict(summary='Можно сравнивать зоны по модели' if can_compare else 'Для сравнения зон ещё не хватает данных',
        capabilities=dict(compare_zones=can_compare,business_economics='scenario' if can_compare else 'insufficient',
            measured_footfall=bool(measured),pdf_regional_basis=bool(manifest and income)),layers=rows,
        manual_input_required=False,note='Готовность описывает доступные входы. Выполнение задания на 100% не подтверждает полноту рынка или точность прогноза.')
