"""Read commercial offers embedded in public Yandex Realty HTML; resume pages.

Only published search pages are requested. JSON is decoded, never executed.
No private API, account, cookies or CAPTCHA bypass is used.
"""
import hashlib,json,math,re,time
from datetime import datetime,timezone
from urllib.parse import urljoin,urlsplit
from bs4 import BeautifulSoup

SOURCE='yandex-realty-rostov'
BASE='https://realty.yandex.ru/rostov-na-donu/'
SECTION_NAMES={'torgovoe-pomeshchenie':'Торговые помещения','pomeshchenie-svobodnogo-naznacheniya':'Свободное назначение',
               'ofis':'Офисы','skladskoe-pomeshchenie':'Склады','proizvodstvennoe-pomeshchenie':'Производство','obshchepit':'Общепит','gotovyj-biznes':'Готовый бизнес'}
ROOTS=[BASE+deal+'/kommercheskaya-nedvizhimost/' for deal in ('kupit','snyat')]

def public_section_url(url):
    parsed=urlsplit(str(url))
    return bool(parsed.scheme=='https' and parsed.hostname=='realty.yandex.ru' and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment
                and any(str(url)==root or str(url) in {root+alias+'/' for alias in SECTION_NAMES} for root in ROOTS))

def parse_page(body,observed):
    soup=BeautifulSoup(body.decode('utf-8',errors='replace'),'html.parser')
    node=soup.select_one('#initial_state_script')
    if not node:raise ValueError('Нет опубликованного каталога: проверка доступа или изменённая страница')
    match=re.match(r'\s*window\.INITIAL_STATE\s*=\s*',node.get_text())
    if not match:raise ValueError('Изменён формат опубликованного каталога')
    state,_=json.JSONDecoder().raw_decode(node.get_text()[match.end():])
    offers=state.get('search',{}).get('offers',{});rows=[]
    for raw in offers.get('entities',[]):
        try:
            location=raw['location'];area=raw['area'];price=raw['price'];point=location.get('point',{})
            if raw.get('offerCategory')!='COMMERCIAL' or location.get('settlementGeoId',location.get('geoId'))!=39:continue
            deal={'SELL':'sale','RENT':'rent'}.get(raw.get('offerType'))
            size=float(area['value']);amount=float(price['value'])
            if not deal or area.get('unit')!='SQUARE_METER' or price.get('currency') not in ('RUR','RUB') or not all(math.isfinite(v) and v>0 for v in (size,amount)):continue
            unit={'WHOLE_OFFER':'total','SQUARE_METER':'per_m2'}.get(price.get('unit'))
            if not unit:continue
            # Agency offers use an external publisher URL but also expose the
            # public aggregator card. Do not discard their published evidence.
            url=urljoin(BASE,str(raw.get('unsignedInternalUrl') or raw['url']))
            if urlsplit(url).hostname!='realty.yandex.ru' or not re.fullmatch(r'/offer/\d+/?',urlsplit(url).path):continue
            types=raw.get('commercial',{}).get('commercialTypes',[])
            kind=next(({'OFFICE':'office','RETAIL':'retail','WAREHOUSE':'warehouse','FREE_PURPOSE':'free_use','PRODUCTION':'production'}[t] for t in types if t in ('OFFICE','RETAIL','WAREHOUSE','FREE_PURPOSE','PRODUCTION')),'land' if types and set(types)=={'LAND'} else 'unknown')
            address=location.get('streetAddress') or location.get('address')
            if not address:continue
            row={'source':SOURCE,'offer_key':str(raw['offerId']),'name':('Аренда' if deal=='rent' else 'Продажа')+f' · {size:g} м² · '+address,
                 'address':location.get('geocoderAddress') or 'Ростов-на-Дону, '+address,'street_address':address,
                 'deal_type':deal,'property_type':kind,'commercial_types':types,'area_m2':size,'price_rub':amount,'price_unit':unit,
                 'rent_period':{'MONTH':'month','YEAR':'year','PER_MONTH':'month','PER_YEAR':'year'}.get(price.get('period')) if deal=='rent' else None,
                 'source_url':url,'observed_at':observed,'source_updated_at':raw.get('updateDate'),
                 'availability':'reported_unavailable' if raw.get('active') is False or raw.get('obsolete') is True else 'reported_available' if raw.get('active') is True else 'unknown',
                 'coordinate_status':'unresolved','coordinate_source':'unresolved',
                 'extraction':'commercial offer embedded in public search HTML; explicit currency, area, price unit and period',
                 'source_sha256':hashlib.sha256(body).hexdigest()}
            if point.get('precision')=='EXACT':
                try:
                    lon,lat=float(point['longitude']),float(point['latitude'])
                    if math.isfinite(lon) and math.isfinite(lat) and 39.45<=lon<=40 and 47.10<=lat<=47.45:
                        row.update(lon=lon,lat=lat,coordinate_status='source_pin',coordinate_source='public listing map pin; not verified entrance',coordinate_source_url=url)
                except (KeyError,TypeError,ValueError):pass
            rows.append(row)
        except (KeyError,TypeError,ValueError):continue
    sections=[]
    for group in state.get('search',{}).get('searchPresets',[]):
        for item in group.get('links',[]):
            alias=item.get('alias');url=item.get('url')
            if alias in SECTION_NAMES and public_section_url(url) and item.get('offersCount',item.get('count',0)):
                sections.append({'url':url,'name':SECTION_NAMES[alias]})
    sections.sort(key=lambda r:list(SECTION_NAMES).index(r['url'].rstrip('/').rsplit('/',1)[-1]))
    pager=dict(offers.get('pager',{}));pager['published_sections']=sections;pager['raw_cards']=len(offers.get('entities',[]))
    pager['pagination_capped']=int(pager.get('totalItems',0))>int(pager.get('totalPages',0))*int(pager.get('pageSize',20))
    return rows,pager

def collect(city,budget,checkpoint_callback=None,cancel_callback=None):
    if city!='rostov':raise ValueError('Источник настроен только для Ростова')
    from .adapters import fetch
    saved=budget.get('cursor') or {}
    # Old cursors remain resumable. A finished version-3 root crawl only needs
    # the first root pages again to discover currently published type sections.
    current=dict(saved.get('current') or {'url':ROOTS[max(0,min(1,int(saved.get('deal',0))))],'page':max(0,min(24,int(saved.get('page',0))))})
    pending=list(saved.get('pending') or ([{'url':ROOTS[1],'page':0}] if current['url']==ROOTS[0] else []))
    visited=set(saved.get('visited',[]));capped=set(saved.get('capped',[]));reported=dict(saved.get('reported',{}))
    discover_only=bool(saved.get('discover_only',budget.get('roots_already_collected',False)))
    for entry in [current,*pending]:
        if not public_section_url(entry.get('url')):raise ValueError('Неподтверждённая ссылка раздела в плане сбора')
        if type(entry.get('page'))!=int or not 0<=entry['page']<25:raise ValueError('Некорректная страница раздела')
    started=time.monotonic();observed=datetime.now(timezone.utc).isoformat();rows=[];seen=set();errors=[];requests=bytes_used=0
    max_pages=min(8,int(budget.get('pages',8)),int(budget.get('requests',8)))
    max_bytes=min(48*1024*1024,int(budget.get('bytes',48*1024*1024)));max_seconds=min(150,int(budget.get('seconds',150)))
    current_name='Продажа · общий поиск';finished=False;section_pages=None;section_page=None
    def section_name(url):
        deal='Продажа' if '/kupit/' in url else 'Аренда'
        alias=url.rstrip('/').rsplit('/',1)[-1]
        return deal+' · '+SECTION_NAMES.get(alias,'общий поиск')
    for _ in range(max_pages):
        if cancel_callback and cancel_callback():raise RuntimeError('Collection cancelled')
        if time.monotonic()-started>=max_seconds or bytes_used>=max_bytes:break
        url=current['url'];page=current['page'];current_name=section_name(url)
        request_url=url+('?page='+str(page+1) if page else '')
        try:
            if requests:time.sleep(3)
            requests+=1
            body,meta=fetch(request_url,{'realty.yandex.ru'},max_bytes=min(6*1024*1024,max_bytes-bytes_used),max_seconds=min(25,max(1,max_seconds-(time.monotonic()-started))),pause_seconds=0)
            bytes_used+=len(body);offers,pager=parse_page(body,meta['observed_at'])
            if pager.get('page')!=page:raise ValueError('Источник вернул другую страницу; обход приостановлен')
            section_page=page+1;section_pages=min(25,int(pager.get('totalPages',1)))
            for row in offers:
                if row['offer_key'] not in seen:rows.append(row);seen.add(row['offer_key'])
            if url in ROOTS:
                reported['sale' if '/kupit/' in url else 'rent']=pager.get('totalItems')
                for section in pager['published_sections']:
                    if section['url'] not in visited and section['url']!=url and not any(e['url']==section['url'] for e in pending):pending.append({'url':section['url'],'page':0})
            if pager['pagination_capped']:capped.add(url)
            if not pager['raw_cards'] and pager.get('totalItems',0)>0:raise ValueError('Источник объявил объекты, но не отдал карточки; прежние данные сохранены')
            # Empty accepted rows are not evidence of an empty remaining catalogue.
            complete=page+1>=min(25,int(pager.get('totalPages',1))) or (discover_only and url in ROOTS)
            if complete:
                visited.add(url)
                if pending:current=pending.pop(0)
                else:finished=True
            else:current={'url':url,'page':page+1}
            if checkpoint_callback:checkpoint_callback({'processed':len(rows),'pages':requests,'requests':requests,'current_section':current_name,'section_page':section_page,'section_pages':section_pages,'completed_sections':len(visited),'remaining_sections':0 if finished else len(pending)+1})
            if finished:break
        except Exception as error:
            if cancel_callback and cancel_callback():raise
            errors.append({'kind':getattr(error,'kind',type(error).__name__),'message':str(error)[:250]});break
    next_cursor=None if finished else {'current':current,'pending':pending,'visited':sorted(visited),'capped':sorted(capped),'reported':reported,'discover_only':discover_only}
    return {'source':SOURCE,'city':city,'observed_at':observed,'offers':rows,'status':'completed' if finished else 'partial',
            'manifest':{'city':city,'source_url':BASE,'method':'public search HTML and published type-section links; resumable pagination',
                        'adapter_version':4,'next_cursor':next_cursor,'catalogue_complete':finished,
                        'reported_city_totals':reported,'reported_total_note':'Source counter; may include duplicate, inactive or inaccessible offers; not the project inventory',
                        'public_pagination_limit':25,'pagination_capped_sections':len(capped),'completed_sections':len(visited),'remaining_sections':0 if finished else len(pending)+1,
                        'current_section':current_name,'next_section':None if finished else section_name(current['url']),
                        'section_page':section_page,'section_pages':section_pages,
                        'coverage_note':'Пройдены доступные страницы опубликованных разделов. Полнота рынка неизвестна; часть разделов ограничена выдачей источника.' if finished else 'Проверяются опубликованные разделы по типам помещений. Повторные объявления объединяются по ID.',
                        'offers':len(rows),'mapped_offers':sum(r.get('lon') is not None for r in rows),
                        'network':{'requests':requests,'pages':requests,'bytes':bytes_used,'seconds':round(time.monotonic()-started,2)},
                        'limits':{'requests':max_pages,'pages':max_pages,'bytes':max_bytes,'seconds':max_seconds},
                        'errors':errors,'world_completeness':'unknown','license':'Public source links preserved; no redistribution rights assumed'}}
