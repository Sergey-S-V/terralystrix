"""Public job offers: salary evidence, never household income or actual payroll."""
import json
import math
import statistics
import time
import re
from datetime import datetime
from urllib.parse import urlencode, urlparse
from .adapters import fetch
from .automatic_sources import fresh
from .models import now
from .config import settings

VERSION = 'labour-market/3-all-models'
REGIONS = {'rostov': '6100000000000', 'moskovsky': '7700000000000'}
ROLES = {'pickup_point': ('пункт выдачи', ('пункт', 'выдач')),
         'coffee': ('бариста', ('бариста',)), 'pharmacy': ('фармацевт', ('фармацевт', 'провизор')),
         'grocery': ('продавец', ('продавец', 'кассир')),
         'beauty': ('парикмахер', ('парикмахер', 'барбер')),
         'food': ('повар', ('повар',))}
ROLES.update({
    'retail_staff':('продавец непродовольственных',('продавец','кассир')),
    'service_staff':('мастер по ремонту',('мастер','ремонт')),
    'medical':('медицинская сестра',('медицин','медсестр')),
    'education_staff':('педагог',('педагог','учител','воспитател')),
    'sport_staff':('тренер',('тренер','инструктор')),
    'auto_staff':('автомеханик',('автомеханик','автослесар','механик','шиномонтаж')),
    'hotel_staff':('администратор гостиницы',('гостиниц','отел','горничн')),
    'office_staff':('бухгалтер',('бухгалтер','юрист','специалист')),
    'transport_staff':('диспетчер',('диспетчер','водител','кассир')),
    'bakery_staff':('пекарь',('пекар','кондитер')),
    'nails_staff':('мастер маникюра',('маникюр','педикюр')),
    'dentist_staff':('стоматолог',('стоматолог',)),
    'vet_staff':('ветеринар',('ветеринар',)),
})

def role_match(title,typical,role):
    required=ROLES[role][1]
    def matches(text):
        return all(w in text for w in required) if role=='pickup_point' else any(w in text for w in required)
    title=str(title).casefold();typical=str(typical or '').casefold()
    if any(w in title for w in ('директор','руководитель','управляющий')):return 'different_seniority'
    if typical and not matches(typical):return 'conflicting_position'
    if role=='coffee' and not typical and any(w in title for w in ('официант','бармен','продавец')):return 'mixed_roles'
    if role=='grocery' and 'непродовольствен' in (typical or title):return 'different_retail_segment'
    return 'matched' if matches(typical or title) else 'unknown'


def parse(body, region, role, observed):
    payload = json.loads(body)
    if str(payload.get('status')) != '200' or not isinstance(payload.get('results', {}).get('vacancies'), list):
        raise ValueError('Изменён ответ API вакансий')
    from .business_evidence import source_day
    today=source_day(observed)
    rows = []
    for wrapped in payload['results']['vacancies']:
        r = wrapped.get('vacancy', {})
        try:
            title = str(r['job-name']); title_lower = title.casefold()
            required = ROLES[role][1]
            if role == 'pickup_point':
                if not all(w in title_lower for w in required): continue
            elif not any(w in title_lower for w in required): continue
            if str(r.get('region', {}).get('region_code')) != region: continue
            if str(r.get('currency', '')).strip(' «»').casefold() not in ('руб.', 'руб', 'rub', 'rur'): continue
            modified = str(r['date_modify'])
            age=(today-source_day(modified)).days
            if not 0 <= age <= 90: continue
            schedule = str(r.get('schedule', '')).casefold()
            if any(w in schedule for w in ('неполный', 'вахт', 'сезон', 'удален', 'удалён')): continue
            lo, hi = float(r.get('salary_min') or 0), float(r.get('salary_max') or 0)
            if not math.isfinite(lo) or not math.isfinite(hi):continue
            lo=lo if lo>0 else None;hi=hi if hi>0 else None
            if not any(v is not None for v in (lo,hi)) or any(v is not None and not 10000<=v<=300000 for v in (lo,hi)):continue
            if lo is not None and hi is not None and lo>hi:continue
            salary_text=str(r.get('salary','')).casefold().strip()
            bound='upper_only' if lo is None else 'lower_only' if hi is None else 'closed_range' if lo!=hi else 'lower_only' if salary_text.startswith('от ') else 'upper_only' if salary_text.startswith('до ') else 'exact'
            match=role_match(title,r.get('typicalPosition'),role)
            comparable=match=='matched' and bound in ('closed_range','exact')
            value=(lo+hi)/2 if comparable else None
            employer=str(r.get('company',{}).get('companycode') or r.get('company',{}).get('inn') or '')
            employer='trudvsem:'+employer if re.fullmatch(r'\d{10,15}',employer) else None
            url = str(r['vac_url'])
            if urlparse(url).hostname != 'trudvsem.ru' or not url.startswith('https://'): continue
            addresses = r.get('addresses', {}).get('address', [])
            if isinstance(addresses, dict): addresses = [addresses]
            for a in addresses:
                lon, lat = float(a['lng']), float(a['lat'])
                if not math.isfinite(lon) or not math.isfinite(lat) or not -180 <= lon <= 180 or not -90 <= lat <= 90: continue
                rows.append(dict(key=str(r['id']), category=role, title=title, salary_min=lo, salary_max=hi,
                    value=value, lon=lon, lat=lat, address=str(a.get('location', ''))[:500],
                    evidence_version=VERSION,typical_position=r.get('typicalPosition'),role_match=match,salary_bound=bound,comparable=comparable,employer_id=employer,
                    schedule=r.get('schedule'), modified_at=modified, observed_at=observed, source_url=url,
                    source='Работа России', unit='рублей; зарплатное предложение',
                    qualification='Предложение работодателя; месячная сопоставимость и сумма до/после удержаний не подтверждены индивидуально.'))
                break
        except (KeyError, ValueError, TypeError): continue
    return rows, int(payload.get('meta', {}).get('total', 0))


def refresh(project, slug, max_seconds=65):
    from .research_routes import save
    from .geoanalysis import projected
    from shapely.geometry import shape, Point
    if slug not in REGIONS: return dict(status='unsupported_scope', records=0, note='Нет зарегистрированного регионального адаптера вакансий')
    path = settings.data_dir/'prepared'/'labour'/f'{slug}.json'
    try: old = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError): old = {}
    def incomplete(attempts):
        return any(r.get('status')=='unavailable' for r in attempts) or {r.get('category') for r in attempts if r.get('status')=='available'}!=set(ROLES)
    cache_complete=old.get('status')=='available' and not incomplete(old.get('attempts',[]))
    if old.get('version') == VERSION and fresh(old, 1 if cache_complete else 1/24):
        rows = old.get('rows', []); result = {k:v for k,v in old.items() if k != 'rows'} | {'reused': True}
        if rows and not cache_complete:result['status']='partial'
    else:
        start = time.monotonic(); rows = []; attempts = []; retained = []
        last_requested=dict(old.get('category_last_requested_at') or {})
        # Rotate bounded requests: an unavailable early profession must not starve later ones.
        roles=sorted(ROLES,key=lambda role:last_requested.get(role,''))
        for role in roles:
            term,_=ROLES[role]
            accepted = []; success = False;complete=False
            for page in range(2):
                remaining = max_seconds - (time.monotonic()-start)
                if remaining < 1:
                    attempts.append(dict(category=role,status='unavailable',reason='Исчерпан общий сетевой бюджет; прежние записи сохранены'))
                    break
                url = 'https://opendata.trudvsem.ru/api/v1/vacancies/region/'+REGIONS[slug]+'?'+urlencode(dict(text=term, offset=page, limit=100))
                try:
                    last_requested[role]=now().isoformat()
                    body, meta = fetch(url, {'opendata.trudvsem.ru'}, max_bytes=3_000_000, max_seconds=min(10, remaining))
                    batch, total = parse(body, REGIONS[slug], role, meta['observed_at'])
                    accepted.extend(batch); success = True
                    attempts.append(dict(category=role, url=url, status='available', accepted=len(batch), reported_total=total, page=page))
                    if total <= (page+1)*100:complete=True;break
                except Exception as error:
                    attempts.append(dict(category=role, url=url, status='unavailable', reason=str(error)[:250])); break
            # Retain old records for failed/incomplete pages without changing their dates.
            keys = {r['key'] for r in accepted}
            if not complete:
                retained.extend(r for r in old.get('rows', []) if r.get('category') == role and r.get('key') not in keys)
            rows.extend(accepted)
        rows.extend(retained)
        rows = list({(r['category'], r['key']):r for r in rows}.values())
        result = dict(version=VERSION, status=('partial' if incomplete(attempts) else 'available') if rows else 'unavailable', observed_at=now().isoformat(),
                      records=len(rows), attempts=attempts, category_last_requested_at=last_requested,pagination_bounded=True, previous_dates_preserved=True)
        from .evidence_storage import write_json
        write_json(path, {**result, 'rows': rows})
    metric = projected(shape(project.territory_geojson), project.analysis_crs).buffer(30000)
    scoped = [r for r in rows if metric.covers(projected(Point(r['lon'], r['lat']), project.analysis_crs))]
    save(project.id, 'labour', scoped, 'Работа России — предложения зарплаты', 'https://trudvsem.ru/opendata/api')
    return {**result, 'records_in_city_surroundings':len(scoped),'comparable_records':sum(r.get('comparable') is True for r in scoped), 'note':'Вакансии в пределах 30 км. Конфликт профессии и односторонняя зарплата не используются для медианы. Нужны 3 сопоставимые вакансии минимум 2 работодателей; это предложения, а не выплаты.'}


def salary_for(rows, category, center, crs, today, points=None):
    from .geoanalysis import projected
    from shapely.geometry import Point
    eligible = {}
    excluded={'role_or_bounds':0,'unknown_employer':0}
    from .business_evidence import source_day
    for r in rows:
        try:
            age=(today-source_day(r['modified_at'])).days
            if r.get('category') != category or not 0 <= age <= 90: continue
            if r.get('comparable') is not True:excluded['role_or_bounds']+=1;continue
            if not r.get('employer_id'):excluded['unknown_employer']+=1;continue
            point=points.get((r['category'],r['key'])) if points is not None else projected(Point(r['lon'],r['lat']),crs)
            if point is None:continue
            distance = center.distance(point)
            if distance > 30000: continue
            value = float(r['value'])
            if not math.isfinite(value) or not 10000 <= value <= 300000: continue
            bounds=(r.get('salary_min'),r.get('salary_max'))
            if not all(type(v) in (int,float) and math.isfinite(v) and 10000<=v<=300000 for v in bounds) or not bounds[0]<=value<=bounds[1]:continue
            eligible[r['key']] = (distance, r)
        except (KeyError, ValueError, TypeError): continue
    near = [r for distance, r in eligible.values() if distance <= 10000]
    near_enough=len(near)>=3 and len({r['employer_id'] for r in near})>=2
    selected=near if near_enough else [r for _,r in eligible.values()]
    values = [r['value'] for r in selected]
    groups={}
    for r in selected:groups.setdefault(r['employer_id'],[]).append(r)
    medians=[statistics.median(r['value'] for r in group) for group in groups.values()]
    enough=len(values)>=3 and len(groups)>=2
    scenario_values={s:round(statistics.median(statistics.median(r[field] for r in group) for group in groups.values())) if enough else None for s,field in (('low','salary_max'),('base','value'),('high','salary_min'))}
    return dict(value=round(statistics.median(medians)) if enough else None, sample_count=len(values),employer_count=len(groups),excluded=excluded,scenario_values=scenario_values,
                radius_m=10000 if near_enough else 30000, basis='vacancy_offers', assumed_normalization=True,
                minimum_rub=min(values, default=None), maximum_rub=max(values, default=None),
                sources=[{k:r.get(k) for k in ('title','typical_position','salary_min','salary_max','employer_id','source_url','modified_at')} for r in selected[:5]],
                note='Медиана по работодателям; повторные объявления одной компании не увеличивают её вес. Сопоставимость месячной занятости и удержаний — допущение. Это не фактическая зарплата.')
