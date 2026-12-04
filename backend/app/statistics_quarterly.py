"""Strict extraction of quarterly income prose in regional official PDFs."""
import io
import re
from pypdf import PdfReader
from .models import now
from .statistics_periods import completed_period


def parse_text(text,region,url):
    from .statistics_refresh import TERRITORIES
    text=re.sub(r'\s+',' ',text).strip()
    header=text[:2500].casefold()
    if region=='Moscow':
        scoped=bool(re.search(r'положение\s+(?:г(?:орода)?\.?\s+)?москвы\b',header))
        wrong='московской области' in header
    else:
        scoped='ростовской области' in header;wrong=False
    if not scoped or wrong:raise ValueError('Территория публикации не подтверждена')
    pattern=(r'(?:среднедушевые денежные доходы(?: населения)?|денежные доходы в среднем на душу населения)'
             r'\s+в\s+(IV|III|II|I|[1-4])\s+квартале\s+(20\d{2})\s*(?:года|г\.)?'
             r'\s*(?:составили|составляют)\s+([\d\s]+(?:[,.]\d+)?)\s+рубл(?:ей|я)\s+в\s+месяц')
    rows=[];name,code,level=TERRITORIES[region]
    for match in re.finditer(pattern,text,re.I):
        quarter={'I':1,'II':2,'III':3,'IV':4}.get(match[1].upper(),None) or int(match[1])
        period=f'{match[2]}-Q{quarter}';value=float(match[3].replace(' ','').replace(',','.'))
        if not completed_period(period,now().date()) or not 1000<=value<=1_000_000:continue
        rows.append({'key':f'per_capita_income_{period}_{region.lower()}','name':'Среднедушевые денежные доходы населения',
            'value':value,'unit':'рублей на человека в месяц','period':period,'territorial_level':level,
            'territory_code':code,'territory_code_system':'OKTMO','territory_name':name,'source_url':url,
            'qualification':'Автоматически извлечённая квартальная региональная публикация; не доход отдельной локации.'})
    if not rows:raise ValueError('Нет однозначного предложения с кварталом, доходом и единицами')
    from .statistics_periods import period_order
    latest=max(period_order(row['period']) for row in rows);best=[row for row in rows if period_order(row['period'])==latest]
    if len({r['value'] for r in best})!=1:raise ValueError('Конфликт квартальных значений')
    return best[0]


def parse_pdf(body,region,url):
    reader=PdfReader(io.BytesIO(body),strict=True)
    if reader.is_encrypted or len(reader.pages)>200:raise ValueError('Неподдерживаемый PDF')
    text=[];size=0
    for page in reader.pages:
        content=page.get_contents()
        if content is not None and len(content.get_data())>4*1024*1024:raise ValueError('Превышен лимит страницы PDF')
        value=page.extract_text() or '';size+=len(value)
        if size>2_000_000:raise ValueError('Превышен лимит текста PDF')
        text.append(value)
    return parse_text('\n'.join(text),region,url)
