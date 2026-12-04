"""Evidence eligibility for monetary scenarios; downloads are not market validation."""
import math
from datetime import datetime,timezone,timedelta
from .statistics_periods import period_order,completed_period

MSK=timezone(timedelta(hours=3))
def business_today():
    from .models import now
    return now().astimezone(MSK).date()

def source_day(value):
    value=datetime.fromisoformat(str(value).replace('Z','+00:00'))
    return value.astimezone(MSK).date() if value.tzinfo else value.date()

def rental_inputs(rows,today):
    accepted=[];rejected={'missing_date':0,'stale':0,'unavailable':0,'invalid_price':0}
    for r in rows:
        if r.get('deal_type')!='rent':continue
        if r.get('availability') in ('reported_unavailable','unavailable','withdrawn','removed','closed'):
            rejected['unavailable']+=1;continue
        try:age=(today-source_day(r['observed_at'])).days
        except (TypeError,ValueError,KeyError):rejected['missing_date']+=1;continue
        if not 0<=age<=30:rejected['stale']+=1;continue
        try:
            values=[r['monthly_total_rub'],r['price_m2_month'],r['area_m2']]
            if not all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in values):raise ValueError()
            if not math.isclose(r['monthly_total_rub']/r['area_m2'],r['price_m2_month'],rel_tol=.01):raise ValueError()
        except (KeyError,TypeError,ValueError):rejected['invalid_price']+=1;continue
        accepted.append(r)
    return accepted,rejected

def select_indicator(rows,key,region,today):
    names={'Rostov':('60000000','Ростовская область'),'Moscow':('45000000','город Москва')}
    if region not in names:return None
    code,name=names[region];selected=[]
    for r in rows:
        try:
            if not (r.get('key')==key or str(r.get('key','')).startswith(key+'_')):continue
            value=r['value']
            if type(value) not in (int,float) or not math.isfinite(value) or not 1000<=value<=1_000_000:continue
            if str(r.get('territory_code'))!=code:continue
            unit=str(r.get('unit','')).casefold()
            if not ('руб' in unit or 'rub' in unit) or not ('месяц' in unit or 'month' in unit) or '%' in unit:continue
            if not r.get('source_url') or not completed_period(r.get('period'),today):continue
            if (today-period_order(r['period'])[0]).days>3*366:continue
            selected.append(r)
        except (TypeError,ValueError,KeyError):continue
    if not selected:return None
    latest=max(period_order(r['period']) for r in selected);current=[r for r in selected if period_order(r['period'])==latest]
    return current[0] if len({r['value'] for r in current})==1 else None

def decision_evidence(inputs,key,coverage,nearby):
    gaps=['Нет проверки спроса и выручки на действующих точках',
          'Полнота реальных конкурентов неизвестна',
          'Чек, частота покупок, маржа и стартовые затраты не подтверждены для этой локации']
    if key=='pickup_point':gaps.append('Тариф и возможность открытия конкретной сети по адресу не подтверждены')
    if not nearby:gaps.append('Аренда основана на справочном ориентире')
    elif len(nearby)<3:gaps.append('Малая выборка аренды')
    if coverage<.8:gaps.append('Неполное покрытие окружения населением')
    year=inputs.get('population',{}).get('year')
    if isinstance(year,int) and datetime.fromisoformat(inputs['today']).year-year>2:gaps.append(f'Население по модели {year} года; заселённость сейчас не проверена')
    return dict(status='exploratory',investment_recommendation=False,revenue_validated=False,
                label='Для сравнения сценариев; решение об открытии не подтверждено',gaps=gaps)
