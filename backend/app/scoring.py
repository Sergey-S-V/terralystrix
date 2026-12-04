"""Fixed thresholds and a shared factor base; a score is never a success probability."""
import math
from .profile_schemas import ProfileConfiguration
from .reports import monthly_rent
ALGORITHM='fixed-common-factors/1'
FACTORS={
 'population':{'name':'Население зоны по модели','units':'persons','note':'Год модели и охват растра сохранены'},
 'poi_count':{'name':'Организации выбранных категорий','units':'objects','note':'Найденные записи; полнота мира и неподтверждённые дубли ограничивают сравнение'},
 'monthly_rent':{'name':'Полная месячная аренда','units':'RUB/month','note':'Площадь и единица исходной цены учитываются'},
 'area_m2':{'name':'Площадь помещения','units':'m²','note':'Собственный ввод из карточки'},
 'nearest_m':{'name':'Ближайший объект выбранных категорий','units':'meters','note':'Расстояние по прямой; отсутствие объекта не равно бесконечности'}
}
def raw_value(row,factor_id,coverage):
    if factor_id=='population':
        value=row.get('population') or {}
        return value.get('people') if value.get('valid_coverage_fraction',0)>=coverage else None
    if factor_id in ('poi_count','nearest_m'):
        quality=row['quality']
        if not quality.get('catalogue_present') or quality.get('coverage_fraction',0)<coverage or quality.get('unavailable_categories'):return None
        return row.get('count' if factor_id=='poi_count' else 'nearest_m')
    if factor_id=='monthly_rent':return monthly_rent(row['candidate'])
    if factor_id=='area_m2':return (row['candidate'].get('premises') or {}).get('area_m2')
    raise ValueError('Неизвестный фактор')
def normalized(value,factor):
    fraction=max(0,min(1,(value-factor.min_value)/(factor.max_value-factor.min_value)))
    return (fraction if factor.direction=='higher' else 1-fraction)*100
def score(rows,configuration):
    profile=ProfileConfiguration.model_validate(configuration)
    facts={row['candidate']['id']:{f.factor_id:raw_value(row,f.factor_id,profile.min_data_coverage) for f in profile.factors} for row in rows}
    active=[f for f in profile.factors if f.weight>0]
    common=[f for f in active if all(facts[row['candidate']['id']][f.factor_id] is not None for row in rows)]
    common_weight=math.fsum(f.weight for f in common)
    common_ids={f.factor_id for f in common}
    results=[]
    for row in rows:
        identity=row['candidate']['id'];values=facts[identity]
        missing_critical=[f.factor_id for f in active if f.critical and values[f.factor_id] is None]
        common_missing_critical=[f.factor_id for f in active if f.critical and f.factor_id not in common_ids]
        known_weight=math.fsum(f.weight for f in active if values[f.factor_id] is not None)
        status='blocked' if missing_critical else 'insufficient_coverage' if common_weight+1e-9<profile.min_weight_coverage else 'preliminary' if common_weight<1-1e-9 or common_missing_critical else 'final'
        factors=[]
        for factor in profile.factors:
            value=values[factor.factor_id];norm=normalized(value,factor) if value is not None else None
            used_weight=factor.weight/common_weight if factor.factor_id in common_ids and common_weight>0 else 0
            factors.append({'id':factor.factor_id,**FACTORS[factor.factor_id],'raw_value':value,'normalized':norm,'direction':factor.direction,'thresholds':[factor.min_value,factor.max_value],'configured_weight':factor.weight,'used_weight':used_weight,'critical':factor.critical,'included_in_comparison':factor.factor_id in common_ids,'contribution':norm*used_weight if used_weight else None,'missing':value is None,'exclusion_reason':None if factor.factor_id in common_ids else 'Отсутствует у одного из сравниваемых кандидатов' if factor.weight else 'Нулевой вес'})
        common_score=math.fsum(f['contribution'] or 0 for f in factors) if common_weight else None
        results.append({'candidate_id':identity,'status':status,'score':round(common_score,6) if common_score is not None and status not in ('blocked','insufficient_coverage') else None,'preliminary_common_score':round(common_score,6) if common_score is not None else None,'known_weight_coverage':round(known_weight,6),'common_weight_coverage':round(common_weight,6),'missing_critical':missing_critical,'common_missing_critical':common_missing_critical,'factors':factors,'rank':None,'preliminary_rank':None,'algorithm':ALGORITHM,'meaning':'Сравнение по выбранному профилю; не вероятность успеха и не прогноз выручки'})
    for row in results:
        value=row['preliminary_common_score']
        if value is not None and row['status']!='blocked':
            row['preliminary_rank']=1+sum(other['status']!='blocked' and other['preliminary_common_score'] is not None and other['preliminary_common_score']>value+1e-6 for other in results)
            if all(r['status']=='final' for r in results):row['rank']=row['preliminary_rank']
    return results
