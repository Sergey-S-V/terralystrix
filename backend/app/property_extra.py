"""Bounded public commercial catalogues; units and location evidence stay explicit."""
import hashlib,json,math,re,time
from datetime import datetime,timezone
from urllib.parse import urljoin,urlsplit
from bs4 import BeautifulSoup
from .property_collectors import ADDRESS_CITY_BBOX,match_address_records

SOURCES={'centrkom-rostov':('rostov','centrkom-rostov.ru','https://centrkom-rostov.ru/catalog'),
         'icx-moskovsky':('moskovsky','icx.ru','https://icx.ru/arenda-pomeshchenij/ulica-bianki/')}

def number(value):
    match=re.search(r'\d[\d\s\u00a0]*(?:[.,]\d+)?',str(value or ''))
    return float(re.sub(r'\s','',match.group()).replace(',','.')) if match else None

def period(text):
    if re.search(r'(?:/|в\s+)\s*(?:мес(?:яц)?|month)',text,re.I):return 'month'
    if re.search(r'(?:/|в\s+)\s*(?:год|year)',text,re.I):return 'year'
    return None

def centrekom_card(body,url,observed):
    soup=BeautifulSoup(body,'html.parser');product=None
    for node in soup.select('script[type="application/ld+json"]'):
        try:data=json.loads(node.get_text())
        except ValueError:continue
        rows=data if isinstance(data,list) else data.get('@graph',[data]) if isinstance(data,dict) else []
        product=next((r for r in rows if isinstance(r,dict) and r.get('@type')=='Product'),product)
    if not product:return None
    offer=product.get('offers') or {};address=(offer.get('availableAtOrFrom') or {}).get('address') or {}
    if address.get('addressLocality')!='Ростов-на-Дону':return None
    types={'Офисы':'office','Торговые помещения':'retail','Склады':'warehouse','Помещения свободного назначения':'free_use'}
    kind=types.get(product.get('category'));props={p.get('name'):p.get('value') for p in product.get('additionalProperty',[]) if isinstance(p,dict)}
    area=number(props.get('Площадь'));price=offer.get('price');function=str(offer.get('businessFunction',''))
    deal='rent' if function.endswith('#LeaseOut') else 'sale' if function.endswith('#Sell') else None
    if not kind or not deal or not area or offer.get('priceCurrency')!='RUB' or not isinstance(price,(int,float)) or not math.isfinite(price) or price<=0:return None
    rental_period=None
    # Require a visible price equal to the JSON-LD amount, plus its period.
    for node in soup.find_all(['p','div','span']):
        text=node.get_text(' ',strip=True)
        if len(text)>200:continue
        match=re.search(r'([\d\s\u00a0]+(?:[.,]\d+)?)\s*(?:₽|руб)',text)
        if match and number(match.group(1))==price and period(text):rental_period=period(text);break
    state=str(offer.get('availability',''))
    return {'source':'centrkom-rostov','offer_key':url.rstrip('/').rsplit('/',1)[-1],'name':product.get('name') or kind,
            'address':'Ростов-на-Дону, '+str(address.get('streetAddress','')),'street_address':address.get('streetAddress'),
            'deal_type':deal,'property_type':kind,'area_m2':area,'price_rub':price,'price_unit':'total','rent_period':rental_period if deal=='rent' else None,
            'source_url':url,'observed_at':observed,'availability':'reported_available' if state.endswith('/InStock') else 'reported_unavailable' if state.endswith('/OutOfStock') else 'unknown',
            'extraction':'public Product/Offer JSON-LD; rent period requires matching visible amount','source_sha256':hashlib.sha256(body).hexdigest()}

def icx_pin(body):
    match=re.search(r'center\s*:\s*\{\s*lat\s*:\s*(-?\d+(?:\.\d+)?),\s*lng\s*:\s*(-?\d+(?:\.\d+)?)',body.decode('utf-8',errors='replace'))
    if not match:return None
    lat,lon=map(float,match.groups());w,s,e,n=ADDRESS_CITY_BBOX['moskovsky']
    return (lon,lat) if w<=lon<=e and s<=lat<=n else None

def icx_card(body,url,observed,pin,building_url):
    soup=BeautifulSoup(body,'html.parser');title=soup.select_one('h2');price=soup.select_one('li.iprice');address=soup.select_one('[class*="address"]')
    if not title or not price or not address or not pin:return None
    title=title.get_text(' ',strip=True);text=price.get_text(' ',strip=True)
    area_match=re.search(r'(\d+(?:[.,]\d+)?)\s*(?:кв\.?\s*м|м²|м2)',title,re.I)
    price_match=re.search(r'([\d\s\u00a0]+(?:[.,]\d+)?)\s*₽\s*/\s*м[²2]',text)
    if 'аренда' not in title.casefold() or not area_match or not price_match:return None
    area=number(area_match.group(1));amount=number(price_match.group(1))
    if not area or not amount:return None
    kind='retail' if re.search('торгов',title,re.I) else 'office' if re.search('офис',title,re.I) else 'warehouse' if re.search('склад',title,re.I) else 'free_use'
    return {'source':'icx-moskovsky','offer_key':url.rstrip('/').rsplit('/',1)[-1],'name':title,'address':address.get_text(' ',strip=True),
            'deal_type':'rent','property_type':kind,'area_m2':area,'price_rub':amount,'price_unit':'per_m2','rent_period':period(text),
            'lon':pin[0],'lat':pin[1],'coordinate_source':'public building map pin; approximate, not verified entrance','coordinate_source_url':building_url,'coordinate_status':'source_pin',
            'source_url':url,'observed_at':observed,'availability':'unknown','extraction':'visible unit title, price and address; period not assumed from catalogue filter',
            'source_sha256':hashlib.sha256(body).hexdigest()}

def collect_extra(source,city,budget,checkpoint_callback=None,cancel_callback=None):
    from .adapters import fetch as safe_fetch
    expected,host,seed=SOURCES[source]
    if city!=expected:raise ValueError('Источник относится к другому городу')
    start=time.monotonic();observed=datetime.now(timezone.utc).isoformat();requests=bytes_used=0
    max_requests=min(40,int(budget.get('requests',40)));max_bytes=min(8*1024*1024,int(budget.get('bytes',8*1024*1024)));max_seconds=min(180,int(budget.get('seconds',150)));max_cards=min(120,int(budget.get('cards',100)))
    rows=[];errors=[];visited=set();pages=0;next_cursor=None
    def get(url):
        nonlocal requests,bytes_used
        if cancel_callback and cancel_callback():raise RuntimeError('Collection cancelled')
        if requests>=max_requests or bytes_used>=max_bytes or time.monotonic()-start>=max_seconds:raise RuntimeError('Collection budget exhausted')
        if requests:time.sleep(1)
        requests+=1
        body,_=safe_fetch(url,{host},max_bytes=min(2_000_000,max_bytes-bytes_used),max_seconds=max(1,min(25,int(max_seconds-(time.monotonic()-start)))),pause_seconds=0)
        bytes_used+=len(body);return body
    def links(soup,pattern):
        return list(dict.fromkeys(urljoin(seed,a['href']) for a in soup.select('a[href]') if urlsplit(urljoin(seed,a['href'])).hostname==host and re.fullmatch(pattern,urlsplit(urljoin(seed,a['href'])).path)))
    try:
        if source=='centrkom-rostov':
            cursor=budget.get('cursor') or {};catalogues=list(cursor.get('catalogues',[seed]));detail_urls=list(cursor.get('details',[]));visited=set(cursor.get('visited',[]));done=set(cursor.get('done',[]))
            # Persist pending catalogues and details, so limits advance the crawl.
            next_cursor={'catalogues':catalogues,'details':detail_urls,'visited':list(visited),'done':list(done)}
            while catalogues and pages<min(8,int(budget.get('pages',8))):
                url=catalogues[0];soup=BeautifulSoup(get(url),'html.parser');catalogues.pop(0);visited.add(url);pages+=1
                for detail in links(soup,r'/catalog/\d+'):
                    if detail not in done and detail not in detail_urls:detail_urls.append(detail)
                for a in soup.select('a[href]'):
                    link=urljoin(seed,a['href'])
                    if re.fullmatch(re.escape(seed)+r'\?page=\d+',link) and link not in visited and link not in catalogues:catalogues.append(link)
                next_cursor.update(visited=sorted(visited))
            while detail_urls and len(rows)<max_cards:
                url=detail_urls[0];row=centrekom_card(get(url),url,observed);detail_urls.pop(0);done.add(url)
                if row:rows.append(row)
                next_cursor.update(done=sorted(done))
                if checkpoint_callback:checkpoint_callback({'processed':len(rows),'pages':pages,'requests':requests})
            if not catalogues and not detail_urls:next_cursor=None
        else:
            soup=BeautifulSoup(get(seed),'html.parser');pages=1
            buildings=links(soup,r'/bc/[a-z0-9-]+/')
            buildings.sort(key=lambda u:(not any(s in u for s in ('bianki','nikitina','atlasova','moskvitina','lapteva')),u))
            for building in buildings:
                body=get(building);pin=icx_pin(body)
                if not pin:continue
                soup=BeautifulSoup(body,'html.parser')
                for url in links(soup,re.escape(urlsplit(building).path)+r'\d+/'):
                    if url in visited:continue
                    visited.add(url);row=icx_card(get(url),url,observed,pin,building)
                    if row:rows.append(row)
                    if len(rows)>=max_cards:break
                if len(rows)>=max_cards:break
                if checkpoint_callback:checkpoint_callback({'processed':len(rows),'pages':pages,'requests':requests})
    except Exception as error:
        if cancel_callback and cancel_callback():raise
        errors.append({'kind':type(error).__name__,'message':str(error)[:250]})
    if source=='centrkom-rostov':match_address_records(rows,budget.get('address_records',[]))
    return {'source':source,'city':city,'observed_at':observed,'offers':rows,'status':'partial' if next_cursor or errors else 'completed','manifest':{'city':city,'source_url':seed,'method':'bounded public catalogue and individual detail pages','adapter_version':2,'next_cursor':next_cursor,'catalogue_complete':not next_cursor and not errors,'offers':len(rows),'mapped_offers':sum(r.get('lon') is not None for r in rows),'network':{'requests':requests,'bytes':bytes_used,'seconds':round(time.monotonic()-start,2)},'limits':{'requests':max_requests,'bytes':max_bytes,'seconds':max_seconds,'cards':max_cards},'errors':errors,'world_completeness':'unknown','license':'Public offers; source links retained; no redistribution rights assumed'}}
