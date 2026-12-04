"""Observed public Don-MT catalogue cards; no prices or coordinates guessed."""
import hashlib,re,time
from urllib.parse import urljoin,urlparse
from bs4 import BeautifulSoup
from .adapters import fetch
from .property_collectors import match_address_records

URL='https://donmt.ru/kommerciya'
DISTRICTS={'Ворошиловский','Железнодорожный','Кировский','Ленинский','Октябрьский','Первомайский','Пролетарский','Советский'}


def parse_cards(body,observed,max_cards=100):
    soup=BeautifulSoup(body.decode('utf-8'),'html.parser');rows=[]
    for card in soup.select('.object-card'):
        title=card.select_one('a.title[href]');price=card.select_one('.price');district=card.select_one('.char-district')
        area=card.select_one('.char-space');floor=card.select_one('.char-floor')
        if not all((title,price,district,area)):continue
        district_text=district.parent.get_text(' ',strip=True)
        if district_text not in {'Район '+name for name in DISTRICTS}:continue
        url=urljoin(URL,title['href']);path=urlparse(url).path
        match=re.fullmatch(r'/kommerciya/(pokupka|arenda)/(\d+)',path)
        if not match or urlparse(url).hostname!='donmt.ru':continue
        name=title.get_text(' ',strip=True)
        if 'коммерческая' not in name.casefold():continue
        address=re.split('коммерческая',name,flags=re.I,maxsplit=1)[1].strip(' ,')
        price_text=price.get_text(' ',strip=True)
        amount=re.fullmatch(r'([\d\s]+(?:[.,]\d+)?)\s*₽',price_text)
        area_match=re.search(r'Площадь:\s*(\d+(?:[.,]\d+)?)\s*м²',area.parent.get_text(' ',strip=True))
        if not address or not amount or not area_match:continue
        deal='sale' if match[1]=='pokupka' else 'rent'
        # No monthly period is asserted for rental cards unless explicitly stated.
        row={'source':'donmt-rostov','offer_key':match[2],'name':name,'street_address':address,
          'address':'Ростов-на-Дону, '+address,'deal_type':deal,'property_type':'unknown',
          'area_m2':float(area_match[1].replace(',','.')),'price_rub':float(re.sub(r'\s','',amount[1]).replace(',','.')),
          'price_unit':'total','rent_period':None,'source_url':url,'observed_at':observed,'availability':'unknown',
          'coordinate_status':'unresolved','coordinate_source':'unresolved',
          'source_sha256':hashlib.sha256(body).hexdigest(),'geographic_evidence':district_text,
          'extraction':'public commercial card; Rostov district label; asking price, availability not confirmed'}
        if floor:
            value=re.match(r'(-?\d+)\s+из\s+\d+',floor.parent.get_text(' ',strip=True))
            if value:row['floor']=int(value[1])
        date=card.select_one('.date')
        if date:row['source_display_date']=date.get_text(' ',strip=True)
        if row['area_m2']>0 and row['price_rub']>0:rows.append(row)
        if len(rows)>=max_cards:break
    return rows


def collect(city,budget,checkpoint_callback=None,cancel_callback=None):
    if city!='rostov':raise ValueError('Каталог Don-MT настроен только для Ростова')
    if cancel_callback and cancel_callback():raise RuntimeError('Collection cancelled')
    queue=list((budget.get('cursor') or {}).get('pages') or [URL]);seen_pages=set((budget.get('cursor') or {}).get('visited',[]));rows=[];seen=set();errors=[];bytes_used=0;started=time.monotonic();requests=0
    from datetime import datetime,timezone
    observed=datetime.now(timezone.utc).isoformat()
    while queue and requests<min(8,int(budget.get('pages',8))):
        url=queue[0]
        try:
            if cancel_callback and cancel_callback():raise RuntimeError('Collection cancelled')
            if bytes_used>=8*1024*1024 or time.monotonic()-started>150:break
            if requests:time.sleep(1)
            requests+=1;body,meta=fetch(url,{'donmt.ru'},max_bytes=min(2_000_000,8*1024*1024-bytes_used),max_seconds=25);bytes_used+=len(body)
            queue.pop(0);seen_pages.add(url)
            for row in parse_cards(body,observed,3000):
                if row['offer_key'] not in seen:rows.append(row);seen.add(row['offer_key'])
            for anchor in BeautifulSoup(body.decode('utf-8'),'html.parser').select('a[href]'):
                link=urljoin(URL,anchor['href'])
                if re.fullmatch(re.escape(URL)+r'\?page=\d+',link) and link not in seen_pages and link not in queue:queue.append(link)
            if checkpoint_callback:checkpoint_callback({'processed':len(rows),'pages':requests,'requests':requests})
        except Exception as error:
            if cancel_callback and cancel_callback():raise
            errors.append({'kind':type(error).__name__,'message':str(error)[:250]});break
    match_address_records(rows,budget.get('address_records',[]))
    return {'source':'donmt-rostov','city':city,'observed_at':observed,'offers':rows,'status':'partial' if queue else 'completed',
      'manifest':{'city':city,'source_url':URL,'method':'public catalogue cards; automatic pagination',
       'adapter_version':2,'next_cursor':{'pages':queue,'visited':sorted(seen_pages)} if queue else None,'catalogue_complete':not queue,
       'network':{'requests':requests,'pages':requests,'bytes':bytes_used,'seconds':round(time.monotonic()-started,2)},'errors':errors,
       'offers':len(rows),'mapped_offers':sum(r.get('lon') is not None for r in rows),
       'world_completeness':'unknown','scope_note':'Only eight Rostov district labels accepted; coordinates require a unique exact OSM address.'}}
