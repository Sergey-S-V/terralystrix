"""Discover current public network conditions; conditional rates remain evidence."""
import json
import re
import time
from urllib.parse import urlparse,urljoin
from bs4 import BeautifulSoup
from .adapters import fetch
from .automatic_sources import fresh
from .models import now
from .config import settings
from .evidence_storage import write_json

VERSION='network-conditions/1'
PROVIDERS={'Ozon':['https://pvz-guide.ozonpartners.ru/finances/reward/','https://pvz.ozon.ru/'],
           'Wildberries':['https://pvz.wb.ru/'],
           'Яндекс Маркет':['https://market.yandex.ru/lp/market-pvz','https://yandex.ru/legal/pvz/']}
DOMAINS={'pvz-guide.ozonpartners.ru','pvz.ozon.ru','www.ozon.ru','pvz.wb.ru','market.yandex.ru','yandex.ru'}

def parse(body,url,brand,observed):
    soup=BeautifulSoup(body,'html.parser')
    for tag in soup(['script','style','nav','footer','form']):tag.decompose()
    title=soup.title.get_text(' ',strip=True) if soup.title else brand
    text=re.sub(r'\s+',' ',soup.get_text(' ',strip=True))
    if len(text)<300 or any(s in title.casefold() for s in ('captcha','доступ ограничен','access denied')):raise ValueError('Нет читаемых публичных условий')
    fragments=[]
    for match in re.finditer(r'вознагражден|тариф|доход|площад|отдельн.{0,12}вход|ограничен|договор',text,re.I):
        start=max(0,match.start()-100);end=min(len(text),match.end()+300)
        if any(start<=oldend and end>=oldstart for oldstart,oldend in fragments):continue
        fragments.append((start,end))
        if len(fragments)>=8:break
    if not fragments:raise ValueError('Страница не содержит характеристик условий ПВЗ')
    return dict(brand=brand,title=title,source_url=url,observed_at=observed,
        statements=[text[a:b] for a,b in fragments],used_as_numeric_tariff=False,
        note='Публичные условия могут зависеть от формата, адреса, лимита за товар и договора. «До X%» не является ставкой расчёта.')

def refresh(project,max_seconds=40):
    from .research_routes import save
    path=settings.data_dir/'prepared'/'network-conditions.json'
    try:old=json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):old={}
    if old.get('version')==VERSION and fresh(old,1 if old.get('rows') else 1/24):
        result=old|{'reused':True}
    else:
        start=time.monotonic();rows=[];attempts=[]
        for brand,urls in PROVIDERS.items():
            found=False
            for url in urls:
                remaining=max_seconds-(time.monotonic()-start)
                if remaining<1:break
                try:
                    body,meta=fetch(url,DOMAINS,max_bytes=3_000_000,max_seconds=min(8,remaining))
                    row=parse(body,meta['url'],brand,meta['observed_at']);row['source_sha256']=meta['checksum'];rows.append(row);found=True
                    attempts.append(dict(brand=brand,url=url,status='available'))
                except Exception as error:attempts.append(dict(brand=brand,url=url,status='unavailable',reason=str(error)[:250]))
            if not found:rows.extend(r for r in old.get('rows',[]) if r.get('brand')==brand)
        result=dict(version=VERSION,status='available' if rows else 'unavailable',observed_at=now().isoformat(),rows=rows,records=len(rows),attempts=attempts)
        write_json(path,result)
    save(project.id,'network_conditions',result.get('rows',[]),'Официальные публичные условия сетей ПВЗ')
    return {k:v for k,v in result.items() if k!='rows'}
