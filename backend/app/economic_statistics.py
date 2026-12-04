"""Strict official wage/expenditure prose; territory, units and periods required."""
import io
import json
import re
import time
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from pypdf import PdfReader
from .adapters import fetch
from .automatic_sources import fresh
from .config import settings
from .models import now
from .evidence_storage import write_json

MONTHS={'январе':1,'феврале':2,'марте':3,'апреле':4,'мае':5,'июне':6,'июле':7,'августе':8,'сентябре':9,'октябре':10,'ноябре':11,'декабре':12}
VERSION='economic-statistics/1'

def parse_text(text,region,url):
    from .statistics_refresh import TERRITORIES
    from .statistics_periods import completed_period,period_order
    text=re.sub(r'\s+',' ',text).strip()
    text=re.sub(r'\bп\s+лата\b','плата',text,flags=re.I);header=text[:3500].casefold()
    scoped=('ростовской области' in header) if region=='Rostov' else bool(re.search(r'(?:положение|города)\s+(?:г(?:орода)?\.?\s+)?москвы\b',header)) and 'московской области' not in header
    if not scoped:raise ValueError('Территория официальной публикации не подтверждена')
    rows=[];name,code,level=TERRITORIES[region]
    labels={'average_wage':r'среднемесячная\s+(?:номинальная\s+)?(?:начисленная\s+)?заработная\s+плата(?:\s+работников(?:\s+организаций)?)?',
            'consumer_expenditure':r'потребительские\s+расходы\s+(?:в\s+среднем\s+)?на\s+душу\s+населения'}
    periods=r'(?:в\s+)?(?P<period>январе|феврале|марте|апреле|мае|июне|июле|августе|сентябре|октябре|ноябре|декабре|[IV]+\s+квартале|первом\s+полугодии|втором\s+полугодии)\s+(?P<year>20\d{2})\s*(?:года|г\.)?'
    for key,label in labels.items():
        pattern=label+r'\s+'+periods+r'\s*(?:по\s+[^.;]{1,150}\s+)?(?:составила|составили|составляют|составляет)\s+(?P<number>\d[\d\s]*(?:[,.]\d+)?)\s+(?P<unit>тыс\.\s*рубл(?:ей|я)?|рубл(?:ей|я))(?P<monthly>\s+в\s+месяц)?'
        for match in re.finditer(pattern,text,re.I):
            token=match['period'].casefold();year=int(match['year'])
            if token in MONTHS:period=f'{year}-{MONTHS[token]:02d}'
            elif 'полугодии' in token:period=f'{year}-H{1 if token.startswith("первом") else 2}'
            else:period=f'{year}-Q'+str({'i':1,'ii':2,'iii':3,'iv':4}.get(token.split()[0],0))
            # Per-capita expenditure over a quarter must explicitly be monthly.
            if key=='consumer_expenditure' and not match['monthly']:continue
            value=float(re.sub(r'\s','',match['number']).replace(',','.'))*(1000 if match['unit'].startswith('тыс') else 1)
            if not completed_period(period,now().date()) or not 1000<=value<=1_000_000:continue
            rows.append(dict(key=f'{key}_{period}_{region.lower()}',name='Начисленная зарплата работников организаций' if key=='average_wage' else 'Потребительские расходы на душу населения',
                value=value,unit='рублей в месяц',period=period,territorial_level=level,territory_code=code,
                territory_name=name,source_url=url,qualification='Региональный агрегат; не зарплата выбранной профессии и не показатель квартала города.'))
    result=[]
    for key in labels:
        series=[r for r in rows if r['key'].startswith(key)]
        if not series:continue
        latest=max(period_order(r['period']) for r in series);selected=[r for r in series if period_order(r['period'])==latest]
        if len({r['value'] for r in selected})==1:result.append(selected[0])
    if not result:raise ValueError('Нет однозначных зарплаты/расходов с периодом и единицами')
    return result

def discover(body,url):
    from .statistics_refresh import DOMAINS
    result=[]
    for a in BeautifulSoup(body,'html.parser').select('a[href]'):
        target=urljoin(url,a['href']);p=urlparse(target);label=a.get_text(' ',strip=True).casefold()
        if len(label)<10:label=a.parent.parent.get_text(' ',strip=True).casefold()
        relevant=bool(re.search(r'социально.экономическ.*положение|заработн.*плат|потребительск.*расход',label))
        if p.hostname in DOMAINS and relevant and (p.path.endswith(('.pdf','.htm','.html')) or re.search(r'/folder/\d+(?:/document/\d+)?$',p.path)):
            years=[int(y) for y in re.findall(r'20\d{2}',label) if int(y)<=now().year]
            result.append((max(years,default=0),target))
    return list(dict.fromkeys(u for _,u in sorted(result,key=lambda x:-x[0])))[:5]

def refresh(region,max_seconds=50):
    from .statistics_refresh import DOMAINS,INDEXES
    from .statistics_periods import period_order
    path=settings.data_dir/'prepared'/f'context-auto-{region.lower()}-economics.json'
    check=settings.data_dir/'prepared'/'economics-checks'/f'{region}.json'
    try:previous=json.loads(check.read_text(encoding='utf-8'))
    except (OSError,ValueError):previous={}
    if previous.get('version')==VERSION and fresh(previous,1 if previous.get('status')=='available' else 1/24) and path.is_file():return {**previous,'reused':True}
    start=time.monotonic();attempts=[];candidates=[];seen=set();queue=({'Rostov':['https://61.rosstat.gov.ru/folder/30195','https://61.rosstat.gov.ru/folder/160546'],'Moscow':[]}.get(region,[])+[u for u in INDEXES.get(region,[]) if urlparse(u).hostname in ('61.rosstat.gov.ru','77.rosstat.gov.ru')])
    while queue and len(seen)<8:
        remaining=max_seconds-(time.monotonic()-start)
        if remaining<1:break
        url=queue.pop(0)
        if url in seen:continue
        seen.add(url)
        try:
            body,meta=fetch(url,DOMAINS,max_bytes=8_000_000,max_seconds=min(10,remaining))
            if body.startswith(b'%PDF-'):
                reader=PdfReader(io.BytesIO(body))
                if reader.is_encrypted or len(reader.pages)>150:raise ValueError('Неподдерживаемая публикация')
                parts=[]
                for page in reader.pages:
                    content=page.get_contents()
                    if content is not None and len(content.get_data())>4_000_000:raise ValueError('Слишком большая страница')
                    parts.append(page.extract_text() or '')
                    if sum(map(len,parts))>2_000_000:raise ValueError('Слишком большой текст')
                rows=parse_text('\n'.join(parts),region,url)
            else:
                links=discover(body,url);queue=links+queue
                try:rows=parse_text(BeautifulSoup(body,'html.parser').get_text(' ',strip=True),region,url)
                except ValueError:rows=[]
            candidates.extend({**r,'observed_at':meta['observed_at'],'source_sha256':meta['checksum']} for r in rows)
            attempts.append(dict(url=url,status='validated' if rows else 'discovered',rows=len(rows)))
        except Exception as error:attempts.append(dict(url=url,status='unavailable',reason=str(error)[:250]))
    try:old=json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):old={}
    accepted=[]
    for key in ('average_wage','consumer_expenditure'):
        oldrows=[r for r in old.get('rows',[]) if r['key'].startswith(key)]
        series=[r for r in candidates if r['key'].startswith(key)]
        if series:
            latest=max(period_order(r['period']) for r in series);new=[r for r in series if period_order(r['period'])==latest]
            previous_period=max((period_order(r['period']) for r in oldrows),default=period_order(None))
            conflicting_revision=any(period_order(r['period'])==latest and r['value']!=new[0]['value'] for r in oldrows)
            if len({r['value'] for r in new})==1 and latest>=previous_period and not conflicting_revision:accepted.append(new[0]);continue
        accepted.extend(oldrows)
    if accepted:write_json(path,dict(kind='demography',region=region,rows=accepted,source='Росстат — зарплата и расходы',observed_at=now().isoformat()))
    result=dict(version=VERSION,status='available' if accepted else 'unavailable',observed_at=now().isoformat(),records=len(accepted),attempts=attempts,previous_dates_preserved=True)
    write_json(check,result);return result
