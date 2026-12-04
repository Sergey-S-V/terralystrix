"""Automatically acquire verified census household aggregates, never pixel facts."""
import hashlib,io,json,math,re,time,zipfile
from uuid import uuid4
from urllib.parse import urljoin,urlparse
from bs4 import BeautifulSoup
from openpyxl import load_workbook
from .adapters import fetch
from .config import settings
from .models import now
from .automatic_sources import fresh

PARSER_VERSION='household-census/1'
NATIONAL='https://rosstat.gov.ru/vpn/2020/Tom8_Chislo_i_sostav_domohozyajstv'
INDEXES={'Moscow':['https://77.rosstat.gov.ru/folder/210976',NATIONAL],
         'Rostov':['https://61.rosstat.gov.ru/folder/57001',NATIONAL]}
DOMAINS={'rosstat.gov.ru','www.rosstat.gov.ru','77.rosstat.gov.ru','61.rosstat.gov.ru'}
EPOCH='2021-10-01' # Census reference date confirmed at the official methodology URL.
METHODOLOGY='https://rosstat.gov.ru/vpn/2020'

def norm(value):
    text=re.sub(r'-\s*\n\s*','',str(value or ''))
    return re.sub(r'\s+',' ',text).strip().casefold().replace('ё','е').replace('домохо-зя','домохозя').replace('чис-лен','числен')

def discover(body,base):
    soup=BeautifulSoup(body,'html.parser');links=[]
    if not re.search(r'(?:перепис[ьи].{0,80}2020|впн.?2020)',soup.get_text(' ',strip=True),re.I):raise ValueError('Не подтверждён раунд переписи страницы')
    for anchor in soup.select('a[href]'):
        url=urljoin(base,anchor['href'])
        if urlparse(url).hostname not in DOMAINS or not urlparse(url).path.casefold().endswith('.xlsx'):continue
        label=norm(anchor.get_text(' ',strip=True))
        if len(label)<20:label=norm(anchor.parent.parent.get_text(' ',strip=True))
        if 'частные домохозяйства по размеру домохозяйства' in label and url not in links:links.append(url)
    return links[:3]

def target(label,region):
    label=norm(label)
    if region=='Moscow' and label in ('москва','г. москва','город москва','г. москва - городские населенные пункты'):
        return 'город Москва','45000000','город федерального значения'
    if region=='Rostov':
        if label=='ростовская область':return 'Ростовская область','60000000','область'
        if label in ('городской округ город ростов-на-дону','город ростов-на-дону','ростов-на-дону'):return 'город Ростов-на-Дону','60701000','городской округ'
    return None

def integer(value):
    if isinstance(value,bool):raise ValueError('Ожидается число домохозяйств, не логическое значение')
    if value in ('-', '–', '—'):return 0 # Census notation: the phenomenon is absent.
    try:number=float(str(value).replace('\xa0','').replace(' ','').replace(',','.'))
    except (TypeError,ValueError):raise ValueError('Некорректное целое значение переписи')
    if not math.isfinite(number) or not number.is_integer() or not 0<=number<=200_000_000:raise ValueError('Некорректное число переписи')
    return int(number)

def parse(body,region,url):
    if len(body)>8*1024*1024:raise ValueError('Превышен размер таблицы переписи')
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        if len(z.infolist())>200 or sum(v.file_size for v in z.infolist())>40*1024*1024:raise ValueError('Превышен распакованный размер таблицы')
    book=load_workbook(io.BytesIO(body),read_only=True,data_only=True);profiles=[]
    try:
        for sheet in book.worksheets[:10]:
            if sheet.max_row>10000 or sheet.max_column>40:continue
            data=list(sheet.iter_rows(max_row=10000,max_col=12,values_only=True))
            if not data or 'частные домохозяйства по размеру домохозяйства' not in norm(data[0][0]):continue
            # Observed standard 11-column layout: totals, members, six size groups,
            # members of 6+ households, published rounded mean. Reject drift.
            head=next((i for i,row in enumerate(data[:15]) if norm(row[1]).replace(' ','')=='числочастныхдомохозяйств'),None)
            if head is None or head+2>=len(data):continue
            if 'численность' not in norm(data[head][2]) or 'средний размер' not in norm(data[head][10]):continue
            if any(not norm(data[head+1][i+2]).startswith(str(i)) for i in range(1,6)):continue
            if '6 и более' not in norm(data[head+1][8]) or 'число домохозяйств' not in norm(data[head+2][8]):continue
            for rownum,row in enumerate(data[head+3:],head+4):
                scope=target(row[0],region)
                if scope is None:continue
                total,members=integer(row[1]),integer(row[2]);counts=[integer(v) for v in row[3:9]];six_members=integer(row[9])
                try:mean=float(str(row[10]).replace(',','.'))
                except (TypeError,ValueError):raise ValueError('Не подтверждён средний размер домохозяйства')
                if total<=0 or total!=sum(counts) or members!=sum((i+1)*n for i,n in enumerate(counts[:5]))+six_members or six_members<6*counts[5] or not math.isfinite(mean) or abs(mean-members/total)>.051:raise ValueError('Итоги, число членов или средний размер переписи не согласуются')
                name,code,level=scope
                values={'households_total':total,'households_members':members,'households_single':counts[0],**{f'households_size_{i}':counts[i-1] for i in range(2,6)},'households_size_6_plus':counts[5],'households_mean_size':mean}
                labels={'households_total':'Частные домохозяйства: всего','households_members':'Численность членов частных домохозяйств','households_single':'Домохозяйства из одного человека','households_mean_size':'Средний размер частного домохозяйства',**{f'households_size_{i}':f'Домохозяйства из {i} человек' for i in range(2,6)},'households_size_6_plus':'Домохозяйства из 6 и более человек'}
                rows=[{'key':key,'name':labels[key],'value':value,'unit':'человек на домохозяйство' if key=='households_mean_size' else 'человек' if key=='households_members' else 'домохозяйств','period':EPOCH,'census_round':'ВПН-2020','territory_name':name,'territory_code':code,'territory_code_system':'OKTMO','territorial_level':level,'source':'Росстат · ВПН-2020','source_url':url,'source_sheet':sheet.title,'source_row':rownum,'data_epoch':EPOCH,'methodology_url':METHODOLOGY,'qualification':'Перепись на 01.10.2021; агрегат исходной территории. Состав семей, возраст и наличие детей не выводятся из размера домохозяйства.'} for key,value in values.items()]
                profiles.append({'territory_name':name,'territory_code':code,'territorial_level':level,'period':EPOCH,'rows':rows})
    finally:book.close()
    if not profiles:raise ValueError('Не найдена однозначная таблица домохозяйств нужной территории')
    if len({p['territory_code'] for p in profiles})!=len(profiles):raise ValueError('Повтор территории в таблице переписи')
    return profiles

def reconcile(candidates,previous):
    selected=[];conflicts=[]
    codes={p['territory_code'] for p in candidates}
    for code in sorted(codes):
        alternatives=[p for p in candidates if p['territory_code']==code]
        signatures={tuple((r['key'],r['value']) for r in p['rows']) for p in alternatives}
        if len(signatures)!=1:conflicts.append({'territory_code':code,'reason':'conflicting_providers'});continue
        chosen=alternatives[0];old=next((p for p in previous if p['territory_code']==code),None)
        if old and old['period']>chosen['period']:conflicts.append({'territory_code':code,'reason':'older_publication'});continue
        if old and old['period']==chosen['period'] and tuple((r['key'],r['value']) for r in old['rows']) not in signatures:
            hashes={p['source_sha256'] for p in alternatives};urls={p['source_url'] for p in alternatives}
            if len(hashes)<2 or len(urls)<2:conflicts.append({'territory_code':code,'reason':'unconfirmed_revision'});continue
        chosen={**chosen,'corroborating_sources':[{'url':p['source_url'],'sha256':p['source_sha256']} for p in alternatives]}
        selected.append(chosen)
    # A failed alternative does not erase a previously validated territory.
    return [p for p in previous if p['territory_code'] not in {r['territory_code'] for r in selected}]+selected,conflicts

def household_basis(rows,city):
    from .context_scope import family
    codes={'rostov':['60701000','60000000'],'moscow':['45000000']}.get(family(city),[])
    for code in codes:
        candidates=[r for r in rows if r.get('key')=='households_mean_size' and r.get('territory_code')==code and r.get('source_sha256') and r.get('source_url') and r.get('unit')=='человек на домохозяйство' and isinstance(r.get('value'),(int,float)) and not isinstance(r['value'],bool) and math.isfinite(r['value']) and 1<=r['value']<=12 and r.get('period')==EPOCH]
        if candidates and len({r['value'] for r in candidates})==1:
            row=candidates[0]
            return {'value':row['value'],'method':'census_reference_assumption','period':row['period'],'territory_name':row['territory_name'],'territory_code':code,'source_url':row['source_url'],'source_sha256':row['source_sha256'],'note':'Средний размер из переписи используется как сценарное допущение; состав домохозяйств конкретной ячейки неизвестен.'}
    return {'value':2.5,'method':'default_assumption','note':'Средний размер 2,5 — сценарное допущение без локального измерения.'}

def refresh(region,max_seconds=60):
    root=settings.data_dir/'raw'/'household-statistics';path=settings.data_dir/'prepared'/f'context-auto-{region.lower()}-households.json';checkpath=root/(region+'.json')
    try:check=json.loads(checkpath.read_text(encoding='utf-8'))
    except (OSError,ValueError):check={}
    if check.get('parser_version')==PARSER_VERSION and fresh(check,7 if check.get('status')=='updated' else 1/24) and (check.get('status')!='updated' or path.is_file()):return {**check,'check_reused':True}
    started=time.monotonic();attempts=[];candidates=[];seen=set();root.mkdir(parents=True,exist_ok=True)
    def download(url):
        remain=max_seconds-(time.monotonic()-started)
        if remain<1:raise ValueError('Исчерпан бюджет переписи')
        return fetch(url,DOMAINS,max_bytes=8*1024*1024,max_seconds=min(15,remain))
    for index in INDEXES.get(region,[]):
        try:
            body,meta=download(index);links=discover(body,index);attempts.append({'url':index,'status':'discovered','tables':len(links)})
            for url in links:
                if url in seen:continue
                seen.add(url)
                try:
                    body,meta=download(url);profiles=parse(body,region,url);digest=hashlib.sha256(body).hexdigest();(root/(digest+'.xlsx')).write_bytes(body)
                    for p in profiles:
                        p.update(source_url=url,source_sha256=digest)
                        p['rows']=[{**r,'observed_at':meta['observed_at'],'source_sha256':digest} for r in p['rows']]
                    candidates.extend(profiles);attempts.append({'url':url,'status':'validated','territory_codes':[p['territory_code'] for p in profiles],'data_epoch':EPOCH})
                except Exception as error:attempts.append({'url':url,'status':'rejected','reason':str(error)[:250]})
        except Exception as error:attempts.append({'url':index,'status':'unavailable','reason':str(error)[:250]})
    try:old=json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):old={}
    selected,conflicts=reconcile(candidates,old.get('household_profiles',[]))
    accepted_codes={p['territory_code'] for p in candidates}-{c['territory_code'] for c in conflicts}
    result={'region':region,'parser_version':PARSER_VERSION,'observed_at':now().isoformat(),'status':'partial' if accepted_codes and conflicts else 'updated' if accepted_codes else 'retained_previous','attempts':attempts,'conflicts':conflicts,'data_epoch':EPOCH,'previous_version_preserved':True}
    if accepted_codes:
        payload={'kind':'demography','region':region,'source':'Росстат · автоматический сбор ВПН-2020','source_url':selected[0]['source_url'],'observed_at':result['observed_at'],'data_epoch':EPOCH,'coverage':None,'rows':[r for p in selected for r in p['rows']],'household_profiles':selected,'quality':['Это агрегаты переписи на 01.10.2021, а не данные текущего года или ячеек GHSL.','Размер домохозяйства не определяет наличие детей, пару или возраст членов.']}
        text=json.dumps(payload,ensure_ascii=False);archive=root/(hashlib.sha256(text.encode()).hexdigest()+'.json');archive.write_text(text,encoding='utf-8');path.parent.mkdir(parents=True,exist_ok=True)
        temp=path.with_suffix('.'+uuid4().hex+'.pending');temp.write_text(text,encoding='utf-8');temp.replace(path)
        result['territory_codes']=[p['territory_code'] for p in selected]
    temp=checkpath.with_suffix('.pending');temp.write_text(json.dumps(result,ensure_ascii=False),encoding='utf-8');temp.replace(checkpath)
    return result
