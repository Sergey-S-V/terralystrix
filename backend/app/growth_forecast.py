"""Conditional demand scenarios from future homes, never a calibrated success probability."""
import math,re
from datetime import date
from .automatic_sources import observation_age

ASSUMPTIONS={
 'slow':{'label':'С задержкой','residents_per_flat':2,'delay_years':1,'settlement_per_year':.25,'maximum_settlement':.9},
 'base':{'label':'Базовый','residents_per_flat':2.5,'delay_years':0,'settlement_per_year':.5,'maximum_settlement':.95},
 'fast':{'label':'Быстрое заселение','residents_per_flat':3.2,'delay_years':0,'settlement_per_year':.75,'maximum_settlement':1},
}


def completion_date(value):
    text=str(value or '')
    if re.fullmatch(r'20\d{2}',text):return date(int(text),12,31)
    if re.fullmatch(r'20\d{2}-\d{2}',text):
        import calendar
        year,month=map(int,text.split('-'));return date(year,month,calendar.monthrange(year,month)[1])
    return date.fromisoformat(text)


def calculate(rows,population,today=None,years=5):
    today=today or date.today();eligible=[];excluded=[];groups={};selected=[]
    from .mvp import _observed_order
    for row in rows:
        key=row.get('key')
        if not key:
            excluded.append({'name':row.get('name'),'reason':'Нет идентификатора корпуса'});continue
        groups.setdefault(key,[]).append(row)
    for key,variants in groups.items():
        newest=max(_observed_order(row.get('observed_at')) for row in variants)
        current=[row for row in variants if _observed_order(row.get('observed_at'))==newest]
        if len({(str(row.get('planned_flats')),str(row.get('commissioning_date'))) for row in current})>1:
            excluded.append({'key':key,'name':current[0].get('name'),'reason':'Конфликт характеристик одного корпуса'});continue
        selected.append(current[0])
    modeled=[];historical=[]
    for row in selected:
        try:
            if isinstance(row.get('planned_flats'),bool):raise ValueError('Неверное число квартир')
            flats=float(row['planned_flats']);completion=completion_date(row['commissioning_date'])
            age=observation_age(row.get('observed_at'))
            if age is None or age>30 or age<0:raise ValueError('Источник требует обновления')
            declaration=row.get('declaration_updated_at')
            if declaration and not 0<=(today-date.fromisoformat(declaration)).days<=180:raise ValueError('Декларация требует обновления')
            if not math.isfinite(flats) or flats<=0 or flats>10000 or not flats.is_integer():raise ValueError('Нет проверенного числа квартир')
            if completion<today:raise ValueError('Прошедший срок не подтверждает будущее заселение')
            if row.get('status') in ('commissioned','occupancy_started','cancelled'):raise ValueError('Не будущее строительство')
            eligible.append({**row,'completion_date':completion.isoformat(),'planned_flats':int(flats)})
        except (KeyError,ValueError,TypeError) as error:
            excluded.append({'key':row.get('key'),'name':row.get('name'),'reason':str(error)})
            # A saved future plan remains usable as a conditional historical scenario.
            if row.get('status')=='planned_secondary_source' and observation_age(row.get('observed_at')) is not None and observation_age(row.get('observed_at'))>=0:
                try:
                    flats=float(row['planned_flats']);completion=completion_date(row['commissioning_date'])
                    if type(row['planned_flats']) in (int,float) and math.isfinite(flats) and 0<flats<=10000 and flats.is_integer() and today<=completion<=date(today.year+10,12,31):
                        historical.append({**row,'planned_flats':int(flats),'completion_date':completion.isoformat(),'quality_status':'historical_plan_scenario'})
                        excluded[-1]['modeled_in_result']=True
                except (ValueError,TypeError,KeyError):pass
            # Only actually observed residential construction gets modeled missing fields.
            age=observation_age(row.get('observed_at'))
            if row.get('status')=='osm_construction_observed' and row.get('is_residential') is True and age is not None and 0<=age<=30:
                flats=row.get('planned_flats')
                valid_flats=type(flats) in (int,float) and math.isfinite(flats) and 0<flats<=10000 and float(flats).is_integer()
                try:completion=completion_date(row.get('commissioning_date'));valid_date=completion>=today
                except (ValueError,TypeError):valid_date=False
                modeled.append({**row,'planned_flats':int(flats) if valid_flats else 100,
                    'commissioning_date':completion.isoformat() if valid_date else f'{today.year+2}-12-31',
                    'completion_date':completion.isoformat() if valid_date else f'{today.year+2}-12-31',
                    'flat_count_estimated':not valid_flats,'completion_date_estimated':not valid_date,
                    'quality_status':'modeled_missing_inputs','estimate_note':'Нет опубликованных параметров: масштаб 100 квартир и срок через 2 года — условные допущения для наблюдаемого жилого строительства.'})
                excluded[-1]['modeled_in_result']=True
    eligible.extend(historical);eligible.extend(modeled)
    people=(population or {}).get('people')
    baseline=float(people) if people is not None and math.isfinite(float(people)) and float(people)>0 and (population or {}).get('status','available')=='available' else None
    normalized_baseline=baseline is None
    if normalized_baseline:baseline=1000.0
    reference=not eligible
    cohorts=eligible or [{'planned_flats':100,'completion_date':f'{today.year+2}-12-31'}]
    timeline=[]
    for year in range(today.year,today.year+years+1):
        projections={}
        for key,model in ASSUMPTIONS.items():
            residents=0
            for home in cohorts:
                completion=date.fromisoformat(home['completion_date'])
                elapsed=max(0,(date(year,12,31)-completion).days/365.25-model['delay_years'])
                occupancy=min(model['maximum_settlement'],elapsed*model['settlement_per_year'])
                residents+=home['planned_flats']*model['residents_per_flat']*occupancy
            projections[key]={'additional_residents':round(residents),'conditional_sales_growth_percent':round(residents/baseline*100,1) if baseline else None}
        timeline.append({'year':year,'scenarios':projections})
    return {'status':'sensitivity' if reference else 'estimated_scenario' if modeled or historical or normalized_baseline else 'scenario','algorithm':'construction-demand-scenarios/2',
       'baseline_population':population,'baseline_normalized':normalized_baseline,'comparison_population':baseline,
       'reference_cohort':{'flats':100,'assumed_completion_year':today.year+2,'meaning':'Если в зоне появятся дополнительные 100 квартир; это не обнаруженный корпус'} if reference else None,
       'eligible_homes':eligible,'excluded_homes':[row for row in excluded if not row.get('modeled_in_result')],'input_gaps':excluded,'modeled_homes':len(modeled),'historical_homes':len(historical),'timeline':timeline,
       'assumptions':ASSUMPTIONS,'probability_of_success':None,
       'fallback_chain':['публикации и резервные каталоги','сохранённые планы','модельные параметры наблюдаемого жилого строительства','расчёт чувствительности при +100 квартирах'],
       'formula':'Условный рост продаж, % = дополнительные жители / жители базовой модели × 100',
       'limitations':['Рост продаж условный: доля рынка, конверсия, доход на жителя и конкуренция считаются неизменными.',
          'Размер семьи и скорость заселения — сценарные допущения, не измерения и не доверительные интервалы.',
          'Переселение местных жителей может уменьшить чистый прирост населения; сценарий считает дополнительную ёмкость жилья.',
          'Базовое население относится к году модели. Результат не является проверенным прогнозом выручки или вероятностью успеха.']}
