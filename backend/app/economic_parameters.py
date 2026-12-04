"""Bounded unattended discovery of public price evidence from collected businesses.

Only explicit JSON-LD RUB offers are accepted. Advertised prices are proxies,
never claimed to be observed tickets, margins or realised turnover.
"""
import json
import math
import re
import statistics
import time
from datetime import date
from urllib.parse import urlparse,urljoin
from bs4 import BeautifulSoup
from .categories import ROWS,enrich,SIGNATURE
from .business_evidence import business_today
from .business_models import PROFILES,VERSION as MODEL_VERSION
from .config import settings
from .models import now

VERSION='automatic-economic-parameters/2'


def stale(project_id):
    """A partial price pass becomes due after an hour, even without new POI datasets."""
    from .automatic_sources import fresh
    path=settings.data_dir/'prepared'/'economics'/f'{project_id}.json'
    try:cached=json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):return True
    return cached.get('version')!=VERSION or cached.get('model_version')!=MODEL_VERSION or cached.get('registry_signature')!=SIGNATURE or not fresh(cached,1/24 if cached.get('partial') else 1)


def prices(body,url,observed):
    soup=BeautifulSoup(body,'html.parser');found=[]
    def visit(value,name='',depth=0):
        if depth>15:return
        if isinstance(value,list):
            for row in value[:500]:visit(row,name,depth+1)
            return
        if not isinstance(value,dict):return
        name=str(value.get('name') or name)[:250]
        types=value.get('@type',[]);types=[types] if isinstance(types,str) else types if isinstance(types,list) else []
        if 'Offer' in types or 'price' in value and 'priceCurrency' in value:
            currency=str(value.get('priceCurrency') or '').upper()
            raw=value.get('price');spec=value.get('priceSpecification') or {}
            spec=spec if isinstance(spec,dict) else {}
            if raw is None:raw=spec.get('price');currency=currency or str(spec.get('priceCurrency') or '').upper()
            try:
                if isinstance(raw,bool):raise ValueError()
                amount=float(str(raw).replace(' ','').replace('\u00a0','').replace(',','.'))
                if currency not in ('RUB','RUR') or not math.isfinite(amount) or not 1<=amount<=20000000:raise ValueError()
                until=value.get('priceValidUntil')
                if until and date.fromisoformat(str(until)[:10])<business_today():raise ValueError()
                unit=str(spec.get('unitText') or spec.get('billingDuration') or '')+' '+name
                if re.search(r'процент|percent|interest|кредит|вклад|apr',unit,re.I):raise ValueError()
                period='month' if re.search(r'месяц|месяч|month|P1M',unit,re.I) else 'transaction'
                if re.search(r'год|annual|year|P1Y|час|hour|от\s|from\s',unit,re.I):raise ValueError()
                found.append(dict(value=amount,period=period,name=name,source_url=url,observed_at=observed,currency='RUB'))
            except (TypeError,ValueError):pass
        for key,item in value.items():
            if isinstance(item,(dict,list)):visit(item,name,depth+1)
    for script in soup.find_all('script',type='application/ld+json')[:50]:
        try:visit(json.loads(script.string or script.get_text()))
        except (ValueError,TypeError):continue
    links=[]
    host=urlparse(url).hostname
    for a in soup.find_all('a',href=True):
        if not re.search(r'цен|прайс|стоим|меню|price|menu|тариф',a.get_text(' ',strip=True),re.I):continue
        linked=urljoin(url,a['href']);p=urlparse(linked)
        if p.hostname==host and p.scheme in ('http','https') and linked!=url and linked not in links:links.append(linked)
    return found[:200],links[:2]


def usable_proxy(rows,profile,today):
    from .business_evidence import source_day
    if not profile['price_proxy_enabled']:return None
    grouped={}
    for row in rows:
        try:
            value=row['value'];age=(today-source_day(row['observed_at'])).days
            if type(value) not in (int,float) or not math.isfinite(value) or not profile['default_parameters']['check']*.1<=value<=profile['default_parameters']['check']*10:continue
            if not 0<=age<=30 or row.get('currency')!='RUB' or row['period']!=('month' if profile['billing_period']=='month' else 'transaction'):continue
            if urlparse(str(row.get('source_url') or '')).scheme not in ('https','http'):continue
            provider=row['provider_id'];grouped.setdefault(provider,[]).append(row)
        except (KeyError,ValueError,TypeError):continue
    if len(grouped)<2 or len({urlparse(r['source_url']).hostname.removeprefix('www.') for rs in grouped.values() for r in rs})<2:return None
    value=statistics.median(statistics.median(r['value'] for r in rs) for rs in grouped.values())
    return dict(value=round(value,2),provider_count=len(grouped),method='Median of provider medians of advertised prices; not actual average ticket',
        unit='RUB/month' if profile['billing_period']=='month' else 'RUB/advertised item or service',
        sources=[{'provider_id':provider,**row} for provider,rows in grouped.items() for row in rows[:3]],
        observed_at=max(r['observed_at'] for rs in grouped.values() for r in rs))


def refresh(project,places,callback=None,max_seconds=35,max_requests=16):
    from .research_routes import save
    from .automatic_sources import fresh
    from .adapters import fetch
    from .evidence_storage import write_json
    path=settings.data_dir/'prepared'/'economics'/f'{project.id}.json'
    try:old=json.loads(path.read_text(encoding='utf-8'))
    except (ValueError,OSError):old={}
    if old.get('version')==VERSION and old.get('model_version')==MODEL_VERSION and old.get('registry_signature')==SIGNATURE and fresh(old,1/24 if old.get('partial') else 1):
        for key,row in old.get('categories',{}).items():
            if callback:callback(key,0,0,'parameters_ready',row)
        return old
    candidates={r['id']:[] for r in ROWS};page_cache=dict(old.get('pages') or {});requested=dict(old.get('category_last_requested_at') or {})
    for raw in places:
        row=enrich(raw);tags=row.get('categories_raw') or {};tags=tags if isinstance(tags,dict) else {}
        url=str(row.get('website') or tags.get('website') or '')
        try:p=urlparse(url)
        except ValueError:continue
        if p.scheme not in ('http','https') or not p.hostname or p.username or p.password:continue
        # Many catalogue URLs still use HTTP although the same website offers TLS.
        # Try HTTPS; the fetcher validates TLS and reports failure without downgrading.
        if p.scheme=='http':url=p._replace(scheme='https').geturl()
        if row.get('status_raw') in ('closed','cancelled','planned'):continue
        provider=str(row.get('brand') or tags.get('brand') or p.hostname.removeprefix('www.')).casefold()
        for key in row['categories']:
            if not any(v['provider_id']==provider for v in candidates[key]):candidates[key].append({'url':url,'provider_id':provider})
    started=time.monotonic();requests=0;categories={};at=now().isoformat();errors=[]
    def count_request():
        nonlocal requests
        if requests>=max_requests:raise ValueError('Исчерпан общий бюджет запросов публичных цен')
        requests+=1
    ordered=sorted(PROFILES,key=lambda key:(PROFILES[key]['aggregate'],requested.get(key,'')))
    for key in ordered:
        profile=PROFILES[key];rows=[];attempts=[]
        if callback:callback(key,0,0,'collecting_parameters',None)
        for source in candidates[key][:3]:
            url=source['url'];cached=page_cache.get(url)
            if cached and fresh(cached,1 if cached.get('prices') else 1/24):payload=cached
            elif time.monotonic()-started>=max_seconds-1 or requests>=max_requests:
                attempts.append({'url':url,'state':'budget_deferred'});continue
            else:
                requested[key]=at
                try:
                    host=urlparse(url).hostname
                    hosts={host.removeprefix('www.'),'www.'+host.removeprefix('www.')}
                    body,meta=fetch(url,hosts,max_bytes=1500000,max_seconds=min(5,max_seconds-(time.monotonic()-started)),on_request=count_request)
                    parsed,links=prices(body,meta['url'],meta['observed_at'])
                    if not parsed and links and requests<max_requests and time.monotonic()-started<max_seconds-2:
                        body,meta=fetch(links[0],hosts,max_bytes=1500000,max_seconds=min(5,max_seconds-(time.monotonic()-started)),on_request=count_request)
                        parsed,_=prices(body,meta['url'],meta['observed_at'])
                    payload={'observed_at':meta['observed_at'],'prices':parsed,'status':'available' if parsed else 'no_explicit_rub_prices'}
                except Exception as error:
                    payload={'observed_at':at,'prices':(cached or {}).get('prices',[]),'status':'source_unavailable','reason':str(error)[:200]}
                    errors.append({'category':key,'url':url,'reason':str(error)[:200]})
                page_cache[url]=payload
            rows.extend({**r,'provider_id':source['provider_id']} for r in payload.get('prices',[]))
            attempts.append({'url':url,'state':payload['status'],'reason':payload.get('reason')})
        proxy=usable_proxy(rows,profile,business_today())
        categories[key]={'state':'public_price_proxy' if proxy else 'reference_assumptions','price_proxy':proxy,
            'sources':(proxy or {}).get('sources',[]),'attempts':attempts,'model':profile['model'],
            'missing':['Маржа, частота обращения, капитал и мощность — сценарные допущения']+([] if proxy else ['Нет двух независимых сопоставимых публичных цен; цена взята из сценарного профиля']),
            'website_candidates':len(candidates[key]),'manual_input_required':False}
        if callback:callback(key,0,0,'parameters_ready',categories[key])
    result={'version':VERSION,'model_version':MODEL_VERSION,'registry_signature':SIGNATURE,'observed_at':at,'categories':categories,'pages':page_cache,
        'category_last_requested_at':requested,'requests':requests,'errors':errors,
        'partial':any(r.get('state') in ('budget_deferred','source_unavailable') for c in categories.values() for r in c['attempts']),
        'manual_input_required':False,'limits':{'requests':max_requests,'seconds':max_seconds}}
    write_json(path,result);save(project.id,'economic_parameters',{'categories':categories,'version':VERSION,'observed_at':at},'Автоматические параметры категорий и публичные цены')
    return result
