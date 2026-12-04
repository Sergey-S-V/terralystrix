"""Discover and validate official income workbooks; retain old data on failure."""
import hashlib
import io
import json
import math
import re
import time
from uuid import uuid4
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from openpyxl import load_workbook
from .adapters import fetch
from .config import settings
from .models import now
from .automatic_sources import fresh
from .statistics_periods import period_order

PARSER_VERSION='statistics-income/5'

DOMAINS={'rosstat.gov.ru','www.rosstat.gov.ru','77.rosstat.gov.ru','61.rosstat.gov.ru'}
INDEXES={
 'Moscow':['https://77.rosstat.gov.ru/folder/64641','https://77.rosstat.gov.ru/','https://rosstat.gov.ru/folder/13397?print=1'],
 'Rostov':['https://61.rosstat.gov.ru/folder/127088/tag/5132','https://61.rosstat.gov.ru/','https://rosstat.gov.ru/folder/13397?print=1'],
}
TERRITORIES={'Moscow':('Москва','45000000','город федерального значения'),
             'Rostov':('Ростовская область','60000000','область')}


def discover(body, base):
    soup=BeautifulSoup(body,'html.parser');result=[];priorities={}
    for anchor in soup.select('a[href]'):
        url=urljoin(base,anchor['href']);label=anchor.get_text(' ',strip=True).casefold()
        if len(label)<15:label=anchor.parent.parent.get_text(' ',strip=True).casefold()
        extension=urlparse(url).path.lower()
        income=bool(re.search(r'среднедушев.*денежн.*доход|денежн.*доход.*душ',label))
        report=bool(re.search(r'социально.экономическ.*положение',label))
        income_article=bool(re.search(r'денежных доходах населения',label)) and bool(re.search(r'/document/\d+',extension))
        if (urlparse(url).hostname in DOMAINS and
            ((extension.endswith('.xlsx') and income) or (extension.endswith('.pdf') and (income or report)) or income_article)):
            if url not in result:result.append(url)
            # This is a download priority only; the actual period is parsed from data.
            years=[int(y) for y in re.findall(r'20\d{2}',label+' '+url) if int(y)<=now().year]
            priorities[url]=max(years,default=0)
    return sorted(result,key=lambda url:-priorities[url])[:3]


def select_update(candidates,previous_rows):
    """An older document or unexplained revision cannot silently replace data."""
    if not candidates:return None,'no_valid_candidates'
    latest=max(period_order(row['period']) for row in candidates)
    best=[row for row in candidates if period_order(row['period'])==latest]
    if len({row['value'] for row in best})!=1:return None,'conflicting_providers'
    previous=[row for row in previous_rows if 'per_capita_income' in row.get('key','')]
    oldperiod=max((period_order(row.get('period')) for row in previous),default=period_order(None))
    if latest<oldperiod:return None,'older_publication'
    same=[row for row in previous if period_order(row.get('period'))==latest]
    if any(row.get('value')!=best[0]['value'] for row in same):
        hashes={row.get('source_sha256') for row in best if row.get('source_sha256')}
        urls={row.get('source_url') for row in best if row.get('source_url')}
        if len(hashes)<2 or len(urls)<2:return None,'unconfirmed_revision'
        return {**best[0],'corroborating_sources':[{'url':r['source_url'],'sha256':r['source_sha256']} for r in best]},'corroborated_revision'
    return best[0],'selected'


def parse_income(body,region,url):
    """Only annual, explicitly labelled RUB/person/month tables are accepted.

    Quarterly and ambiguous merged headers are rejected, rather than assigning
    the last visible number to the wrong year or mistaking a growth percentage.
    """
    import zipfile
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        if len(archive.infolist())>200 or sum(i.file_size for i in archive.infolist())>40*1024*1024:
            raise ValueError('Превышен лимит распакованной таблицы')
    book=load_workbook(io.BytesIO(body),read_only=True,data_only=True)
    accepted=[];name,code,level=TERRITORIES[region]
    try:
        for sheet in book.worksheets[:10]:
            rows=list(sheet.iter_rows(min_row=1,max_row=min(sheet.max_row,500),max_col=min(sheet.max_column,40),values_only=True))
            from .statistics_income_tables import vertical
            series=vertical(rows,region,url)
            if series:accepted.append(series);continue
            intro=' '.join(str(c) for row in rows[:15] for c in row if c is not None).casefold()
            if not re.search(r'среднедушев.*доход|доход.*душ',intro):continue
            if not re.search(r'рубл|руб\.',intro) or 'месяц' not in intro:continue
            if re.search(r'квартал|полугод|январ|в процентах|в %',intro):continue
            headers=[]
            for index,row in enumerate(rows[:20]):
                years={col:int(str(value).strip().replace('.0','')) for col,value in enumerate(row)
                       if re.fullmatch(r'20\d{2}(?:\.0)?',str(value).strip())}
                if years:headers.append((index,years))
            if len(headers)!=1:continue
            header,years=headers[0]
            matching=[row for row in rows[header+1:] if any(re.sub(r'\s+',' ',str(c)).strip().casefold() in
                        ({'москва','г. москва','город москва'} if region=='Moscow' else {'ростовская область'}) for c in row[:3])]
            if len(matching)!=1:continue
            for col,year in years.items():
                value=matching[0][col]
                if year>now().year-1 or year<now().year-3 or isinstance(value,bool):continue
                try:number=float(str(value).replace('\xa0','').replace(' ','').replace(',','.'))
                except (ValueError,TypeError):continue
                if not math.isfinite(number) or not 1000<=number<=1_000_000:continue
                accepted.append({'key':f'per_capita_income_{year}_{region.lower()}',
                  'name':'Среднедушевые денежные доходы населения','value':number,
                  'unit':'рублей на человека в месяц','period':str(year),'territorial_level':level,
                  'territory_code':code,'territory_code_system':'OKTMO','territory_name':name,
                  'source_url':url,'qualification':'Автоматически извлечённая годовая региональная таблица; не показатель отдельной локации.'})
    finally:book.close()
    if not accepted:raise ValueError('Нет однозначной годовой таблицы дохода с территорией и единицами')
    latest=max(period_order(r['period']) for r in accepted);values=[r for r in accepted if period_order(r['period'])==latest]
    if len({r['value'] for r in values})!=1:raise ValueError('Конфликт значений одного периода')
    return values[0]


def refresh(region,max_seconds=45):
    path=settings.data_dir/'prepared'/f'context-auto-{region.lower()}-income.json'
    checkpath=settings.data_dir/'raw'/'statistics-refresh'/f'{region}.json'
    try:previous=json.loads(checkpath.read_text(encoding='utf-8'))
    except (OSError,ValueError):previous={}
    # Success: daily check. Failed providers: shorter retry, never a day-long outage cache.
    if previous.get('parser_version')==PARSER_VERSION and fresh(previous,1 if previous.get('status')=='updated' else 1/24) and (previous.get('status')!='updated' or path.is_file()):return {**previous,'check_reused':True}
    attempts=[];candidates=[];seen_documents=set();archived_checksums=set();started=time.monotonic()
    def download(url):
        remaining=max_seconds-(time.monotonic()-started)
        if remaining<1:raise ValueError('Исчерпан бюджет обновления статистики')
        return fetch(url,DOMAINS,max_bytes=8*1024*1024,max_seconds=min(12,remaining))
    for index in INDEXES.get(region,[]):
        try:
            body,meta=download(index);links=discover(body,index)
            attempts.append({'url':index,'status':'discovered','tables':len(links)})
            for url in links:
                if url in seen_documents:continue
                seen_documents.add(url)
                try:
                    body,meta=download(url)
                    if body.startswith(b'%PDF-'):
                        from .statistics_quarterly import parse_pdf
                        row=parse_pdf(body,region,url);extension='.pdf'
                    elif body.startswith(b'PK'):row=parse_income(body,region,url);extension='.xlsx'
                    else:
                        from .statistics_income_tables import parse_html
                        row=parse_html(body,region,url);extension='.html'
                    # A fallback index can expose the same document more than
                    # once. Keep one immutable archive per provider checksum;
                    # duplicate links must not create duplicate source files.
                    if meta.get('checksum') not in archived_checksums:
                        raw=settings.data_dir/'raw'/'statistics-refresh'/(hashlib.sha256(body).hexdigest()+extension)
                        raw.parent.mkdir(parents=True,exist_ok=True)
                        if not raw.exists():raw.write_bytes(body)
                        elif hashlib.sha256(raw.read_bytes()).hexdigest()!=hashlib.sha256(body).hexdigest():raise ValueError('Повреждён архив исходной таблицы')
                        archived_checksums.add(meta.get('checksum'))
                    row['source_sha256']=meta['checksum'];row['observed_at']=meta['observed_at'];candidates.append(row)
                    attempts.append({'url':url,'status':'validated','period':row['period']})
                except Exception as error:attempts.append({'url':url,'status':'rejected','reason':str(error)[:250]})
        except Exception as error:attempts.append({'url':index,'status':'unavailable','reason':str(error)[:250]})
    result={'region':region,'parser_version':PARSER_VERSION,'observed_at':now().isoformat(),'attempts':attempts,'status':'retained_previous','previous_version_preserved':True}
    if candidates:
        try:old=json.loads(path.read_text(encoding='utf-8'))
        except (ValueError,OSError):old={}
        selected,reason=select_update(candidates,old.get('rows',[]))
        result['selection_reason']=reason
        if selected:
            payload={'kind':'demography','region':region,'source':'Росстат — автоматический сбор','source_url':selected['source_url'],'observed_at':selected['observed_at'],'rows':[selected],'quality':['Региональный доход не является измерением дохода жителей рабочей зоны.']}
            path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_suffix('.'+uuid4().hex+'.pending')
            text=json.dumps(payload,ensure_ascii=False)
            archive=settings.data_dir/'raw'/'statistics-refresh'/(hashlib.sha256(text.encode()).hexdigest()+'.json')
            archive.parent.mkdir(parents=True,exist_ok=True);archive.write_text(text,encoding='utf-8')
            temp.write_text(text,encoding='utf-8');temp.replace(path)
            result.update(status='updated',period=selected['period'],source_url=selected['source_url'])
    checkpath.parent.mkdir(parents=True,exist_ok=True);pending=checkpath.with_suffix('.'+uuid4().hex+'.pending');pending.write_text(json.dumps(result,ensure_ascii=False),encoding='utf-8');pending.replace(checkpath)
    return result
