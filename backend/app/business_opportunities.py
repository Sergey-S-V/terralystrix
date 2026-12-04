"""Comparable business hypotheses. Monetary ranges are scenarios, never probabilities."""
import hashlib
import json
import math
import statistics
from datetime import date, datetime
from shapely.geometry import Point, shape, mapping, box
from shapely.strtree import STRtree
from .geoanalysis import projected
from .mvp import classify_poi
from .categories import ROWS, LABELS, SIGNATURE as CATEGORY_SIGNATURE, enrich

VERSION = 'business-opportunities/12-all-models3'
from .business_models import PROFILES,profiles_for
from .economic_demand import captured_demand,audience_share,monthly_volume

SCENARIOS = {
    'low': dict(demand=.55, check=.8, margin=.75, rent=1.2, salary=1.15, outside=1.2, settlement=.25),
    'base': dict(demand=1, check=1, margin=1, rent=1, salary=1, outside=.75, settlement=.5),
    'high': dict(demand=1.5, check=1.2, margin=1.25, rent=.85, salary=.9, outside=.45, settlement=.75),
}



def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, default=str).encode()).hexdigest()


def category(row):
    tags=row.get('categories_raw') or row.get('rawtags') or {}
    kind=classify_poi(row.get('name',''),tags).get('category')
    if kind in PROFILES:return kind
    if tags.get('shop') in ('hairdresser','beauty') or any(w in str(row.get('name','')).casefold() for w in ('салон красоты','парикмахер','барбершоп')):return 'beauty'
    if tags.get('amenity') in ('restaurant','fast_food','food_court') or 'food' in (row.get('categories') or []):return 'food'
    return None


def future_homes(rows, today):
    """No invented flats/dates or historical plans. Conflicting buildings are excluded."""
    from .growth_forecast import completion_date
    groups={};result=[]
    for r in rows:
        if r.get('key'):groups.setdefault(str(r['key']),[]).append(r)
    for variants in groups.values():
        newest=max(str(r.get('observed_at') or '') for r in variants)
        selected=[r for r in variants if str(r.get('observed_at') or '')==newest]
        if len({(str(r.get('planned_flats')),str(r.get('commissioning_date'))) for r in selected})!=1:continue
        r=selected[0]
        try:
            age=(today-datetime.fromisoformat(str(r['observed_at']).replace('Z','+00:00')).date()).days
            flats=r['planned_flats'];when=completion_date(r['commissioning_date'])
            if type(flats) not in (float,int) or not math.isfinite(flats) or not 0<flats<=10000 or not float(flats).is_integer():continue
            if not 0<=age<=30 or when<today or not r.get('source_url') or r.get('status') in ('planned_secondary_source','commissioned','cancelled','occupancy_started'):continue
            if not all(type(r.get(k)) in (float,int) and math.isfinite(r[k]) for k in ('lon','lat')):continue
            result.append({**r,'completion_date':when.isoformat()})
        except (ValueError,TypeError,KeyError):continue
    return result


def finance(profile, orders, check, rent, salary, scenario):
    s=SCENARIOS[scenario];gmv=orders*check*s['check']
    margin=min(.95,profile['margin']*s['margin'])
    revenue=gmv*margin if profile['model'] in ('commission','throughput') else gmv
    contribution=revenue if profile['model'] in ('commission','throughput') else revenue*margin
    costs=rent*s['rent']+profile['staff']*salary*1.3*s['salary']+profile['fixed']
    reserve=revenue*.06  # Scenario expense reserve; not a tax regime claim.
    unit=check*s['check']*(margin*(1-.06) if profile['model'] in ('commission','throughput') else margin-.06)
    profit=contribution-costs-reserve
    return dict(orders_month=round(orders,1),breakeven_orders_month=round(costs/max(unit,1),1),gmv_rub=round(gmv),revenue_rub=round(revenue),profit_rub=round(profit),costs_rub=round(costs+reserve),
                breakeven_orders_day=round(costs/max(unit,1)/30,1),orders_day=round(orders/30,1),
                payback_months=round(profile['capital']/profit,1) if profit>0 else None)


def calculate(inputs, horizon=0, progress=None, category_progress=None):
    from pyproj import Transformer
    from shapely import transform
    profiles=profiles_for(inputs)
    crs=inputs['crs'];forward=Transformer.from_crs(4326,crs,always_xy=True)
    def projected(geometry,ignored_crs):return transform(geometry,forward.transform,interleaved=False)
    territory=shape(inputs['territory']);metric=projected(territory,crs)
    inverse=Transformer.from_crs(crs,4326,always_xy=True)
    today=date.fromisoformat(inputs['today'])
    household_basis=inputs.get('household_basis') or {'value':2.5,'method':'default_assumption','note':'Размер домохозяйства 2,5 — допущение'}
    population=inputs.get('population',{});origins=[]
    for f in population.get('features',[]):
        p=f.get('properties',{});people=p.get('people')
        if type(people) not in (int,float) or not math.isfinite(people) or people<0:continue
        geom=projected(shape(f['geometry']),crs).intersection(metric)
        if geom.is_empty or geom.area<1:continue
        # Raster valid area is retained separately; density cannot invent NoData residents.
        origins.append(dict(geometry=geom,point=geom.representative_point(),people=people,
                            coverage=min(1,(p.get('valid_area_m2') or 0)/geom.area)))
    origin_tree=STRtree([r['geometry'] for r in origins]) if origins else None
    cells=[o['geometry'] for o in origins]
    if not cells:
        w,s,e,n=metric.bounds
        step=max(500,math.ceil(math.sqrt(max(metric.area,(e-w)*(n-s))/2000)/500)*500)
        for x in range(math.floor(w/step),math.ceil(e/step)):
            for y in range(math.floor(s/step),math.ceil(n/step)):
                g=box(x*step,y*step,(x+1)*step,(y+1)*step).intersection(metric)
                if not g.is_empty and g.area>1:cells.append(g)
                if len(cells)>=2000:break
            if len(cells)>=2000:break
    places=[];competitors={k:[] for k in profiles};temporary={k:[] for k in profiles}
    for raw in inputs.get('places',[]):
        r=enrich(raw)
        if r.get('status_raw') in ('closed','cancelled','planned') or r.get('status') in ('closed','cancelled') or r.get('operating_status')=='permanently_closed':continue
        if r.get('source_id')=='overture' and r.get('confidence')==0:continue
        p=projected(Point(r['lon'],r['lat']),crs);places.append((r,p))
        # Use the same hierarchical membership as the map, including aggregate groups.
        for k in (key for key in profiles if key in r['categories']):
            competitors[k].append(p)
            if r.get('status_raw')=='temporarily_closed' or r.get('operating_status')=='temporarily_closed':temporary[k].append(p)
    place_tree=STRtree([p for _,p in places]) if places else None
    comp_trees={k:STRtree(v) for k,v in competitors.items() if v}
    from .business_evidence import rental_inputs,decision_evidence
    eligible_rents,rental_rejections=rental_inputs(inputs.get('offers',[]),today)
    offers=[(r,projected(Point(r['lon'],r['lat']),crs)) for r in eligible_rents]
    offer_tree=STRtree([p for _,p in offers]) if offers else None
    homes=[(r,projected(Point(r['lon'],r['lat']),crs)) for r in future_homes(inputs.get('construction',[]),today)]
    income=inputs.get('income');salary=inputs.get('salary')
    income_value=float(income['value']) if income and float(income.get('value',0))>0 else None
    salary_value=float(salary['value']) if salary and float(salary.get('value',0))>0 else 45000
    from .labour_market import salary_for
    from .local_environment import summarise
    labour_points={}
    for r in inputs.get('labour',[]):
        try:labour_points[(r['category'],r['key'])]=projected(Point(r['lon'],r['lat']),crs)
        except (ValueError,TypeError,KeyError):continue
    environment=[]
    for r in inputs.get('environment',[]):
        try:environment.append((r,projected(shape(r['geometry']),crs)))
        except (ValueError,TypeError,KeyError):continue
    environment_tree=STRtree([g for _,g in environment]) if environment else None
    income_factor=max(.6,min(1.6,(income_value/50000)**.35)) if income_value else 1
    from .report_estimates import REGIONS,age_profile
    region=next((REGIONS[c['region']] for c in inputs.get('contexts',[]) if c.get('region') in REGIONS),None)
    ages=age_profile(region['age_counts']) if region else None
    footfall=[]
    for r in inputs.get('footfall',[]):
        try:
            age=(today-datetime.fromisoformat(str(r['end']).replace('Z','+00:00')).date()).days
            rate=float(r['rate_per_minute'])
            if 0<=age<=30 and math.isfinite(rate) and rate>=0:footfall.append(r)
        except (ValueError,TypeError,KeyError):continue
    transit=[]
    for r in inputs.get('transit',[]):
        try:transit.append(projected(Point(float(r['stop_lon']),float(r['stop_lat'])),crs))
        except (ValueError,TypeError,KeyError):continue
    results=[]
    for i,g in enumerate(cells[:2000]):
        if progress and i%20==0:progress(i,len(cells))
        center=g.representative_point();categories={}
        for key,p in profiles.items():
            if p['aggregate']:continue
            radius=p['radius'];catchment=center.buffer(radius);supported=catchment.intersection(metric).area/catchment.area
            wage=salary_for(inputs.get('labour',[]),p['salary_category'],center,crs,today,labour_points)
            effective_salary=wage['value'] or salary_value
            wage.update(used_value=effective_salary,assumed=wage['value'] is None and not bool(salary),
                        selected_basis='vacancy_offers' if wage['value'] else 'regional_average' if salary else 'reference')
            environment_summary=summarise([environment[int(j)][0] for j in environment_tree.query(catchment,predicate='intersects')]) if environment_tree else summarise([])
            origin_indices=origin_tree.query(catchment,predicate='intersects') if origin_tree else []
            local=[];residents=0;valid_area=0
            for idx in origin_indices:
                o=origins[int(idx)];fraction=o['geometry'].intersection(catchment).area/o['geometry'].area
                people=o['people']*fraction;residents+=people;valid_area+=o['geometry'].intersection(catchment).area*o['coverage']
                if people>0:local.append((o['point'],people))
            comp_indices=comp_trees[key].query(center.buffer(radius*3),predicate='intersects') if key in comp_trees else []
            comp=[competitors[key][int(idx)] for idx in comp_indices]
            distances=[center.distance(c) for c in comp];nearest=min(distances,default=None)
            temporary_count=sum(center.distance(pt)<=radius for pt in temporary[key])
            poi_indices=place_tree.query(catchment,predicate='intersects') if place_tree else []
            infrastructure=sum(bool(set(places[int(idx)][0].get('categories') or []) & {'transport','education','office','retail'}) for idx in poi_indices)
            # Access affects attraction mildly; POI counts are never measured pedestrians.
            stop_count=sum(center.distance(pt)<=radius for pt in transit)
            access=1+min(.2,infrastructure*.005+stop_count*.01)
            measured=[r for r in footfall if center.distance(projected(Point(r['lon'],r['lat']),crs))<=radius]
            # Observed window rate affects attractiveness through an explicit sensitivity,
            # never an invented 24/7 volume or added independent resident pool.
            flow_factor=max(.8,min(1.2,1+(statistics.median(r['rate_per_minute'] for r in measured)-20)/100)) if measured else 1
            age_factor=audience_share(p,ages)
            access*=flow_factor
            rent_indices=offer_tree.query(center.buffer(2000),predicate='intersects') if offer_tree else []
            rent_rows=[offers[int(idx)][0] for idx in rent_indices if p['area_range'][0]<=offers[int(idx)][0]['area_m2']<=p['area_range'][1] and offers[int(idx)][0].get('property_type') not in ('land',) and (p['family']=='auto' or offers[int(idx)][0].get('property_type') not in ('warehouse','industrial'))]
            nearby=sorted(rent_rows,key=lambda r:center.distance(projected(Point(r['lon'],r['lat']),crs)))[:10]
            rent_rate=statistics.median(r['price_m2_month'] for r in nearby) if nearby else 1000
            rent=rent_rate*p['area'];future=[]
            for r,pt in homes:
                when=date.fromisoformat(r['completion_date'])
                if center.distance(pt)<=radius and when<=date(today.year+horizon,today.month,min(today.day,28)) and horizon>0:
                    years=max(0,(date(today.year+horizon,today.month,min(today.day,28))-when).days/365.25)
                    future.append((pt,r['planned_flats']*household_basis['value'],years,r))
            scenarios={};captured={}
            customer_origins=local
            if p['model']=='business_clients':
                customer_origins=[(places[int(j)][1],1.0) for j in poi_indices if key not in places[int(j)][0]['categories'] and set(places[int(j)][0]['categories']) & {'retail','food','services','office','auto','health','education','sport','entertainment','accommodation'}]
            for name,s in SCENARIOS.items():
                new_people=sum(total*min(.95,years*s['settlement']) for _,total,years,_ in future)
                pool=customer_origins+([] if p['model']=='business_clients' else [(pt,total*min(.95,years*s['settlement'])) for pt,total,years,_ in future])
                demand=captured_demand(pool,comp,center,access,radius,s['outside'])*age_factor
                captured[name]=round(demand,1)
                check=p['check']*(1 if p.get('price_evidence') or p['model'] in ('business_clients','occupancy','throughput') else income_factor)
                orders=monthly_volume(p,demand,s,access,sum(d<=radius for d in distances))
                expenditure=inputs.get('expenditure')
                # Cap category purchases by a stated share of regional expenditure,
                # rather than interpreting all local household income as category revenue.
                budget_share=p['budget_share']
                if budget_share and expenditure and float(expenditure.get('value',0))>0:
                    orders=min(orders,demand*float(expenditure['value'])*budget_share*s['demand']/check)
                scenario_salary=wage['scenario_values'].get(name) or effective_salary
                scenarios[name]=finance(p,orders,check,rent,scenario_salary,name)
                scenarios[name]['salary_reference_rub']=scenario_salary
                scenarios[name]['future_residents_scenario']=round(new_people)
            coverage=valid_area/catchment.area
            gaps=[]
            if not origins:gaps.append('Нет слоя населения: денежный результат не определён')
            elif coverage<.8:gaps.append('Окружение покрыто населением менее чем на 80%; спрос за границей неизвестен')
            if not nearby:gaps.append('Нет сопоставимой аренды: 1 000 ₽/м²/мес — допущение')
            elif len(nearby)<3:gaps.append('Мало сопоставимых объявлений аренды')
            if not income:gaps.append('Нет регионального дохода; средний чек задан профилем')
            if wage['assumed']:gaps.append('Зарплата 45 000 ₽ — допущение; недостаточно сопоставимых вакансий')
            elif wage['selected_basis']=='vacancy_offers':gaps.append('Зарплата по предложениям работодателей; месячная сопоставимость и удержания — допущение')
            elif wage['selected_basis']=='regional_average':gaps.append('Региональная средняя зарплата; это не ставка выбранной профессии')
            if environment_summary['barriers']:gaps.append('В окружении есть картографические барьеры; радиус по прямой может завышать доступность')
            if not measured:gaps.append('Нет измеренного потока; используется доступность инфраструктуры')
            if not ages:gaps.append('Нет возрастного профиля региона')
            gaps+=p['parameter_evidence'].get('missing',[])
            if p['model'] in ('occupancy','throughput'):gaps.append('Загрузка/поток заданы сценариями, фактические посетители не измерены')
            if p['model']=='business_clients':gaps.append('Спрос оценивается по учтённым организациям; полнота рынка и бюджеты компаний неизвестны')
            if not p['comparison_eligible']:gaps.append(p['format_note'])
            if inputs.get('catalogue_incomplete') or not places:gaps.append('Каталог организаций неполон')
            if temporary_count:gaps.append(f'Учтены временно закрытые конкуренты: {temporary_count}; постоянное прекращение работы не подтверждено')
            quality='insufficient' if not origins or coverage<.5 or not places else 'limited' if gaps else 'scenario'
            profit=scenarios['base']['profit_rub'];roi=profit/p['capital']
            supported_money=bool(origins) and coverage>=.5 and bool(places)
            score=round((50+40*math.tanh(roi*3))*min(1,coverage/.8),1) if supported_money else None
            decision='insufficient' if quality=='insufficient' else 'unfavorable' if profit<=0 else 'sensitive' if scenarios['low']['profit_rub']<=0 else 'promising'
            if not supported_money:
                for sc in scenarios.values():
                    for k in ('gmv_rub','revenue_rub','profit_rub','orders_day','orders_month','breakeven_orders_day','breakeven_orders_month','payback_months'):sc[k]=None
            categories[key]=dict(label=p['label'],score=score,decision=decision,quality=quality,scenarios=scenarios,model_available=True,model_type=p['model'],parameter_evidence=p['parameter_evidence'],format_note=p['format_note'],
                residents=round(residents) if origins else None,captured_customers=captured['base'] if origins else None,coverage=round(coverage,3),territory_coverage=round(supported,3),
                competitors=sum(d<=radius for d in distances),nearest_competitor_m=round(nearest) if nearest is not None else None,
                temporarily_closed_competitors=temporary_count,
                infrastructure=infrastructure,transit_stops=stop_count,measured_footfall_samples=len(measured),
                factors=dict(income_multiplier=round(income_factor,3),regional_age_multiplier=round(age_factor,3),
                    accessibility_multiplier=round(access,3),measured_window_flow_multiplier=round(flow_factor,3),
                    footfall_windows=[{k:r.get(k) for k in ('start','end','count','rate_per_minute','method','source')} for r in measured[:5]]),
                rent=dict(total_rub=round(rent),price_m2_month=round(rent_rate),area_m2=p['area'],sample_count=len(nearby),assumed=not bool(nearby)),
                salary=wage,environment=environment_summary,
                decision_evidence=decision_evidence(inputs,key,coverage,nearby),
                competitor_evidence=dict(opening_hours_known=sum(bool(places[int(j)][0].get('opening_hours')) and key in places[int(j)][0]['categories'] for j in poi_indices),
                                         observation_dates=sorted({str(places[int(j)][0].get('observed_at')) for j in poi_indices if key in places[int(j)][0]['categories'] and places[int(j)][0].get('observed_at')})),
                offers=[{k:r.get(k) for k in ('offer_key','source','source_url','address','area_m2','monthly_total_rub','observed_at','lon','lat')} for r in nearby[:3]],
                construction=[{k:r.get(k) for k in ('key','name','source_url','planned_flats','completion_date')} for _,_,_,r in future],
                gaps=gaps,assumptions=p,probability_of_success=None)
        from copy import deepcopy
        from .categories import ancestors
        for key,p in profiles.items():
            if not p['aggregate']:continue
            children=[(k,r) for k,r in categories.items() if key in ancestors([k]) and not profiles[k]['aggregate']]
            chosen_key,chosen=max(children,key=lambda item:(item[1]['score'] is not None,item[1]['score'] if item[1]['score'] is not None else -1))
            selected=deepcopy(chosen)
            selected.update(label=p['label'],aggregate=True,selected_format=chosen_key,selected_format_label=chosen['label'])
            selected['format_competitors']=chosen['competitors']
            selected['format_nearest_competitor_m']=chosen['nearest_competitor_m']
            radius=selected['assumptions']['radius']
            group_indices=comp_trees[key].query(center.buffer(radius*3),predicate='intersects') if key in comp_trees else []
            group_distances=[center.distance(competitors[key][int(index)]) for index in group_indices]
            selected['competitors']=sum(d<=radius for d in group_distances)
            selected['nearest_competitor_m']=round(min(group_distances)) if group_distances else None
            selected['gaps']=[f"Раздел сравнивает подкатегории; денежный сценарий показан для формата {chosen['label']}"]+selected['gaps']
            categories[key]=selected
        if category_progress and (i%5==0 or i==len(cells[:2000])-1):
            for key,row in categories.items():category_progress(key,i+1,len(cells[:2000]),'completed' if i==len(cells[:2000])-1 else 'running',row)
        eligible=[(k,r) for k,r in categories.items() if r['decision'] not in ('insufficient','unfavorable') and not profiles[k]['aggregate'] and profiles[k]['comparison_eligible']]
        winner=max(eligible,key=lambda item:(item[1]['score'],item[1]['scenarios']['low']['profit_rub']))[0] if eligible else None
        geom=transform(g,inverse.transform,interleaved=False).intersection(territory)
        results.append(dict(id=str(i),geometry=mapping(geom),lon=geom.representative_point().x,lat=geom.representative_point().y,categories=categories,best_category=winner))
    from .business_models import VERSION as models_version
    category_summary={k:{'cells_total':len(results),'cells_done':len(results),'money_cells':sum(c['categories'][k]['score'] is not None for c in results),'state':'completed','parameters':profiles[k]['parameter_evidence']['state']} for k in profiles}
    return dict(version=VERSION,models_version=models_version,category_summary=category_summary,category_registry_signature=CATEGORY_SIGNATURE,cells=results,profiles=profiles,horizon_years=horizon,
        created_at=datetime.now().astimezone().isoformat(),input_hash=digest(inputs),population={k:v for k,v in population.items() if k!='features'},
        evidence={**inputs.get('evidence',{}),'rental_rejections':rental_rejections},income=income,salary=salary,demographic_basis=region,expenditure=inputs.get('expenditure'),scenario_assumptions=SCENARIOS,network_conditions=inputs.get('network_conditions',[]),household_basis=household_basis,
        limitations=['Это сравнительная гипотеза, не вероятность успеха и не проверенный прогноз выручки.',
            'Частота покупок, средний чек, маржа/вознаграждение, штат, расходы, стартовый капитал и доля захвата — сценарные допущения.',
            'Население распределено равномерно внутри ячейки 500 м; зоны оцениваются по прямой, без барьеров и фактических маршрутов.',
            'Региональные доходы применяются одинаково ко всем ячейкам; полнота конкурентов и доступность помещения не подтверждены.',
            'Измеренный поток показывается отдельно и не суммируется с жителями во избежание двойного счёта. Нет потока — нет выдуманного измерения.',
            'Профили ПВЗ не различают тарифы брендов. Оборот товаров и доход владельца ПВЗ разделены.',
            'Лицензии, ограничения сетей, конкретное помещение и условия договора требуют отдельной проверки. Диапазоны — сценарии, не доверительный интервал.'])
