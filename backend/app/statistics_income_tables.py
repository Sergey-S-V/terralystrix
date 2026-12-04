"""Explicit RUB/month series and regional income prose with real statistical periods."""
import re,math
from bs4 import BeautifulSoup
from .models import now
from .statistics_periods import completed_period,period_order

def row(value,period,region,url,qualification):
    from .statistics_refresh import TERRITORIES
    name,code,level=TERRITORIES[region]
    return {'key':f'per_capita_income_{period}_{region.lower()}','name':'Среднедушевые денежные доходы населения','value':round(value,4),'unit':'рублей на человека в месяц','period':period,'territory_name':name,'territory_code':code,'territory_code_system':'OKTMO','territorial_level':level,'source_url':url,'qualification':qualification}

def latest(rows):
    if not rows:return None
    last=max(period_order(r['period']) for r in rows);best=[r for r in rows if period_order(r['period'])==last]
    if len({r['value'] for r in best})!=1:raise ValueError('Конфликт значений одного периода дохода')
    return best[0]

def vertical(rows,region,url):
    title=' '.join(str(v) for v in rows[0] if v is not None).casefold() if rows else ''
    if not re.search(r'среднедушев.*денежн.*доход',title):return None
    scoped=bool(re.search(r'(?:г\.|города)\s*москвы',title)) and 'московской области' not in title if region=='Moscow' else 'ростовской области' in title
    if not scoped:return None
    units={i for r in rows[:5] for i,v in enumerate(r) if re.fullmatch(r'рубл(?:ей|и)\s+в\s+месяц(?:\s*\d+\))?',re.sub(r'\s+',' ',str(v)).strip().casefold())}
    if len(units)!=1:return None
    column=units.pop();year=None;accepted=[]
    for index,cells in enumerate(rows,1):
        label=re.sub(r'\s+',' ',str(cells[0])).strip()
        header=re.fullmatch(r'(20\d{2})\s+год(?:\s*\d+\))?',label,re.I)
        if header:year=int(header[1]);continue
        if not year or not now().year-3<=year<=now().year:continue
        match=re.fullmatch(r'(IV|III|II|I)\s+квартал(?:\s*\d+\))?',label,re.I)
        period=f'{year}-Q'+str({'I':1,'II':2,'III':3,'IV':4}[match[1].upper()]) if match else str(year) if label.casefold()=='год' else None
        if not period or not completed_period(period,now().date()):continue
        v=cells[column]
        if isinstance(v,bool):continue
        try:number=float(str(v).replace(' ','').replace('\xa0','').replace(',','.'))
        except (TypeError,ValueError):continue
        if not math.isfinite(number) or not 1000<=number<=1_000_000:continue
        result=row(number,period,region,url,'Прямой ряд Росстата: рублей в месяц. Квартальные и предварительные значения не превращаются в годовые.');result['source_row']=index;accepted.append(result)
    return latest(accepted)

def parse_html(body,region,url):
    soup=BeautifulSoup(body,'html.parser')
    for node in soup.select('script,style'):node.decompose()
    text=re.sub(r'\s+',' ',soup.get_text(' ',strip=True))
    if region!='Rostov' or 'Ростовской области' not in text:raise ValueError('Территория регионального сообщения не подтверждена')
    pattern=(r'Среднедушевые денежные доходы населения(?: области| Ростовской области)?\s+'
             r'в\s+январе[–—-](июне|декабре)\s+(20\d{2})\s+года\s+составили\s+'
             r'([\d\s]+(?:[,.]\d+)?)\s+рубл(?:ей|я)\s+в\s+месяц')
    accepted=[]
    for m in re.finditer(pattern,text,re.I):
        period=m[2]+'-H1' if m[1].casefold()=='июне' else m[2]
        number=float(m[3].replace(' ','').replace(',','.'))
        if completed_period(period,now().date()) and now().year-3<=int(m[2])<=now().year and 1000<=number<=1_000_000:
            accepted.append(row(number,period,region,url,'Официальное региональное сообщение, предварительная оценка. Январь-июнь сохраняется как полугодие, не как II квартал.'))
    result=latest(accepted)
    if result is None:raise ValueError('Не найдено однозначное сообщение с периодом, среднедушевым доходом и единицами')
    return result
