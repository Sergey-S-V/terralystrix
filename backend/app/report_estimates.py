"""Auditable scenarios, not calibrated footfall, subscriber or fiscal observations."""
import math
from collections import Counter

MOSCOW_SOURCE='https://77.rosstat.gov.ru/storage/mediabank/2024%20%D0%B3%D0%BE%D0%B4%287%29_1097603.pdf'
ROSTOV_SOURCE='https://61.rosstat.gov.ru/storage/mediabank/%D0%95%D0%B6%D0%B5%D0%B3%D0%BE%D0%B4%D0%BD%D0%B8%D0%BA_2023%21.pdf'
# Verified primary tables, 2024 five-year counts. Cached source year is preserved.
REGIONS={
 'Moscow':{'year':2024,'scope':'Москва целиком','source_url':MOSCOW_SOURCE,'age_counts':[613.3,685.4,671.4,570.7,694.2,679.8,873.5,1163.6,1103.3,966.4,861.7,789.9,913.0,852.9,1710.7],'male_percent':6104.9/13149.8*100},
 'Rostov':{'year':2024,'scope':'Городское население Ростовской области','source_url':ROSTOV_SOURCE,'gender_source_url':'https://61.rosstat.gov.ru/storage/mediabank/%D0%95%D0%B6%D0%B5%D0%B3%D0%BE%D0%B4%D0%BD%D0%B8%D0%BA_2023%284%29.pdf','age_counts':[120776,162415,151487,139678,136260,144714,211177,259993,242263,205356,180824,161475,190303,176565,333103],'male_percent':1000/2181*100},
}

def age_profile(counts):
    if len(counts)!=15 or any(v<0 for v in counts) or sum(counts)<=0:raise ValueError('Нужны 15 возрастных групп с положительным итогом')
    groups=[sum(counts[:3])+.6*counts[3],.4*counts[3]+counts[4],sum(counts[5:7]),sum(counts[7:9]),sum(counts[9:11]),sum(counts[11:13]),sum(counts[13:])]
    return dict(zip(['До 18','От 18 до 25','От 25 до 35','От 35 до 45','От 45 до 55','От 55 до 65','От 65'],[v/sum(counts)*100 for v in groups]))

def income_profile(mean,cv=.75):
    if not math.isfinite(mean) or mean<=0 or cv<=0:raise ValueError('Недопустимый средний доход или коэффициент вариации')
    sigma=math.sqrt(math.log(1+cv*cv));mu=math.log(mean)-sigma*sigma/2
    cdf=lambda value:(1+math.erf((math.log(value)-mu)/(sigma*math.sqrt(2))))/2
    edges=[0,*[cdf(v) for v in (30000,50000,70000,100000)],1]
    return dict(zip(['До 30 тыс. руб.','От 30 до 50 тыс. руб.','От 50 до 70 тыс. руб.','От 70 до 100 тыс. руб.','От 100 тыс. руб.'],[(b-a)*100 for a,b in zip(edges,edges[1:])]))

def derive(data):
    from .statistics_periods import period_order
    contexts=[r for c in data.get('context',[]) if c.get('kind')=='demography' for r in c.get('rows',[])]
    income=max((r for r in contexts if 'per_capita_income' in r.get('key','')),key=lambda r:period_order(r.get('period')),default=None)
    expenditure=max((r for r in contexts if 'consumer_expenditure' in r.get('key','')),key=lambda r:period_order(r.get('period')),default=None)
    region=next((c['region'] for c in data.get('context',[]) if c.get('region') in REGIONS),None)
    population=(data['calculation'].get('population') or {}).get('people')
    if population is None or region is None or income is None:raise ValueError('Для расчётного отчёта нужны слой населения и проверенный региональный доход; автосбор не нашёл достаточных входов')
    baseline=REGIONS[region];counts=Counter()
    for r in data['objects']:
        if r['distance_m']<=500:
            for category in r.get('categories',[]):counts[category]+=1
    weights={'Розничная торговля':counts['retail'],'Питание':counts['food'],'Медицина':counts['health'],'Образование':counts['education'],'Услуги':counts['services']}
    total=sum(weights.values())
    shares={key:v/total*100 for key,v in weights.items()} if total else {key:0 for key in weights}
    # Scenario assumptions are deliberately explicit and carry sensitivity bounds.
    spend=float(expenditure['value']) if expenditure else float(income['value'])*.65
    people=float(population);workers=counts['office']*20+(counts['retail']+counts['food'])*5
    from .household_statistics import household_basis
    basis=household_basis(contexts,data.get('city',''));household_size=basis['value'];household_range=[min(2,household_size*.8),max(3.2,household_size*1.2)]
    scenarios={'household_size':household_size,'household_size_range':household_range,'income_cv':.75,'income_cv_range':[.5,1],'transactions_month':90,'transactions_month_range':[60,120],'consumption_fraction_if_missing':.65,'consumption_fraction_range':[.5,.85],'office_workers':20,'other_business_workers':5,'worker_count_multiplier_range':[.5,2],'walking_trips_day':2,'walking_share_near_point':.05,'walking_share_range':[.01,.15]}
    metrics={'status':'estimated','algorithm':'open-input-scenarios/1','population_people':people,'households':people/household_size,'households_range':[people/household_range[1],people/household_range[0]],'mean_income_rub':income['value'],'mean_household_income_rub':income['value']*household_size,'monthly_expenditure_per_person_rub':spend,'average_check_rub':spend/90,'average_check_range_rub':[spend/120,spend/60],'workers':workers,'workers_range':[workers*.5,workers*2],'walking_people_hour':people*2*.05/24,'walking_people_hour_range':[people*2*.01/24,people*2*.15/24],'category_supply_shares':shares,'regional_gender':{'Мужчины':baseline['male_percent'],'Женщины':100-baseline['male_percent']},'regional_age':age_profile(baseline['age_counts']),'modeled_income':income_profile(float(income['value'])),'baseline':baseline,'income_source':income,'spending_source':expenditure,'assumptions':scenarios,'limitations':['Сценарий не откалиброван на потоках или кассах; диапазоны отражают выбранные допущения, не статистический доверительный интервал.','Региональная демография не является измерением аудитории конкретного здания.','Структура инфраструктуры не показывает интересы людей или доли реальных чеков.','Расчёт сотрудников использует числа организаций, не площадь и фактическую штатную численность.','Не оцениваются гражданство, миграционный статус, кадастровые и конструктивные характеристики без прямого источника.']}
    metrics['household_basis']=basis
    cells=[]
    for i,f in enumerate((data.get('population_grid') or {}).get('features',[])):
        residents=f['properties'].get('people')
        if residents is None:continue
        from shapely.geometry import shape,Point
        geometry=shape(f['geometry']);local=[r for r in data['objects'] if geometry.covers(Point(r['lon'],r['lat']))]
        worker_estimate=sum(20 if 'office' in r.get('categories',[]) else 5 if set(r.get('categories',[]))&{'retail','food'} else 0 for r in local)
        cells.append({'cell_id':str(i),'geometry':f['geometry'],'residents':residents,'workers':worker_estimate,'gender':metrics['regional_gender'],'age':metrics['regional_age'],'income':metrics['modeled_income'],'category_supply_shares':shares,'visitor_types':{'Организаций':len(local),'Офисов':sum('office' in r.get('categories',[]) for r in local),'Объектов питания':sum('food' in r.get('categories',[]) for r in local)}})
    data['estimates']=metrics
    if data.get('mobile_analytics',{}).get('status')!='available':
        population_year=(data['calculation'].get('population') or {}).get('year')
        data['mobile_analytics']={'status':'estimated','cells':cells,'source':f'ОЦЕНКА: GHSL {population_year}; демография {baseline["year"]}; доход {income.get("period","региональный источник")}','period_start':None,'period_end':None,'input_periods':{'population_year':population_year,'demographic_year':baseline['year'],'income_period':income.get('period'),'expenditure_period':expenditure.get('period') if expenditure else None,'household_census_period':basis.get('period')},'spending_scope':'Сценарный средний чек = региональные расходы / 90 условных покупок в месяц. Доли категорий — структура предложения организаций, не кассовые чеки или выручка.'}
    return metrics
