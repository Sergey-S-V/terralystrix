import hashlib
import html
import ipaddress
import json
import asyncio
import socket
from datetime import datetime,timezone
from urllib.parse import urlparse, urljoin
import httpx
from bs4 import BeautifulSoup

class AdapterError(Exception):
    def __init__(self,kind,message,retry_after=0):
        super().__init__(message); self.kind=kind; self.retry_after=retry_after

def validate_records(records,source):
    from .schemas import PlaceOut
    from pydantic import ValidationError
    normalized=[]
    for record in records:
        try:
            value=PlaceOut.model_validate({**record,'id':'validation','source_id':source,'manual_fields':[]})
        except ValidationError as error:
            fields=sorted({str(item['loc'][0]) for item in error.errors()})
            raise AdapterError('schema_changed','Некорректные поля источника: '+', '.join(fields)) from error
        normalized.append(value.model_dump(exclude={'id','source_id','manual_fields','mark'}))
    return normalized

def validate_url(url, domains):
    parsed=urlparse(url)
    if parsed.scheme!='https' or parsed.username or parsed.password or parsed.port not in (None,443):
        raise AdapterError('invalid_input','Разрешены только HTTPS URL без учётных данных')
    if parsed.hostname not in domains:
        raise AdapterError('invalid_input','Домен не разрешён адаптером')
    try: addresses=socket.getaddrinfo(parsed.hostname,443,type=socket.SOCK_STREAM)
    except OSError: raise AdapterError('transient_network','Не удалось разрешить домен')
    if any(not ipaddress.ip_address(x[4][0]).is_global for x in addresses):
        raise AdapterError('invalid_input','Внутренний адрес запрещён')

async def _fetch(url,domains,max_bytes,form,max_seconds,on_request,pause_seconds):
    from .official_tls import context_for
    for redirect in range(4):
        await asyncio.to_thread(validate_url,url,domains)
        if redirect: await asyncio.sleep(pause_seconds)
        if on_request: await asyncio.to_thread(on_request)
        async with httpx.AsyncClient(timeout=httpx.Timeout(min(25,max_seconds),connect=min(8,max_seconds)),follow_redirects=False,trust_env=False,verify=context_for(urlparse(url).hostname),headers={'User-Agent':'Bestplaces-local-pilot/0.1'}) as client:
            try:
                async with client.stream('POST' if form else 'GET',url,data=form) as response:
                    if response.status_code in (301,302,303,307,308):
                        url=urljoin(url,response.headers.get('location',''))
                        form=None
                        continue
                    if response.status_code in (401,403): raise AdapterError('access_required',f'HTTP {response.status_code}: требуется ручное действие')
                    if response.status_code==429:
                        delay=response.headers.get('retry-after','10')
                        if delay.isdigit(): seconds=int(delay)
                        else:
                            try:
                                from email.utils import parsedate_to_datetime
                                seconds=int((parsedate_to_datetime(delay)-datetime.now(timezone.utc)).total_seconds())
                            except (ValueError,TypeError): seconds=10
                        raise AdapterError('rate_limited','HTTP 429', max(0,min(120,seconds)))
                    if response.status_code>=500: raise AdapterError('transient_network',f'HTTP {response.status_code}')
                    if response.status_code>=400: raise AdapterError('permanent_unavailable',f'HTTP {response.status_code}')
                    buffer=bytearray()
                    async for chunk in response.aiter_bytes():
                        buffer.extend(chunk)
                        if len(buffer)>max_bytes: raise AdapterError('resource_limit','Ответ превысил бюджет размера')
                    return bytes(buffer),{'url':url,'status':response.status_code,'checksum':hashlib.sha256(buffer).hexdigest(),'observed_at':datetime.now(timezone.utc).isoformat(),'requests':redirect+1}
            except httpx.HTTPError as error: raise AdapterError('transient_network',type(error).__name__)
    raise AdapterError('invalid_input','Слишком много редиректов')

def fetch(url,domains,max_bytes=4*1024*1024,form=None,max_seconds=120,on_request=None,pause_seconds=1):
    async def bounded():
        try:
            async with asyncio.timeout(max_seconds):
                return await _fetch(url,domains,max_bytes,form,max_seconds,on_request,pause_seconds)
        except TimeoutError: raise AdapterError('resource_limit','Исчерпан общий HTTP бюджет времени')
    return asyncio.run(bounded())

def normalize_osm(payload):
    if not isinstance(payload.get('elements'),list): raise AdapterError('schema_changed','Нет массива OSM elements')
    if payload.get('remark'): raise AdapterError('resource_limit','Overpass вернул неполный ответ: '+str(payload['remark'])[:200])
    records=[]
    for element in payload['elements']:
        tags=element.get('tags',{}); point=element.get('center',element)
        if 'lon' not in point or 'lat' not in point: continue
        raw={k:tags[k] for k in ('shop','amenity','office','public_transport','railway','brand','operator','delivery','healthcare','leisure','sport','tourism','craft','cuisine','beauty','hairdresser') if k in tags}
        if not any(k in raw for k in ('shop','amenity','office','public_transport','railway','healthcare','leisure','tourism','craft')): continue
        groups=[]
        for k,v in raw.items():
            if k=='shop': group='retail'
            elif k in ('public_transport','railway') or v in ('bus_station','taxi'): group='transport'
            elif v in ('school','kindergarten','college','university'): group='education'
            elif v in ('clinic','hospital','pharmacy','dentist','doctors'): group='health'
            elif v in ('cafe','restaurant','fast_food','bar','pub','food_court'): group='food'
            elif k=='office': group='office'
            else: group='services'
            groups.append(group)
        external=f"{element['type']}/{element['id']}"
        records.append({'external_id':external,'name':tags.get('name') or tags.get('brand') or next(iter(raw.values())),'lon':point['lon'],'lat':point['lat'],'categories':sorted(set(groups)),'categories_raw':raw,'address':', '.join(tags[k] for k in ('addr:city','addr:street','addr:housenumber') if tags.get(k)) or None,'phone':tags.get('phone') or tags.get('contact:phone'),'website':tags.get('website') or tags.get('contact:website'),'opening_hours':tags.get('opening_hours'),'coordinate_precision':'osm node' if element['type']=='node' else 'geometry center','source_url':'https://www.openstreetmap.org/'+external,'source_updated_at':None,'schema_version':'osm-json/1','adapter_version':'osm/1'})
        for key in ('description','wheelchair'):
            value=tags.get('description:ru') or tags.get(key) if key=='description' else tags.get(key)
            if isinstance(value,str) and value.strip():records[-1][key]=value.strip()[:2000]
    return records

def extract_vkusvill_catalogue(body):
    soup=BeautifulSoup(body,'html.parser')
    # Observed public variable. JSONDecoder reads only JSON, never executes JavaScript.
    block=next((x.get_text() for x in soup.find_all('script') if 'shopListItems=' in x.get_text()),None)
    if not block: raise AdapterError('schema_changed','Нет наблюдаемого shopListItems')
    start=block.index('shopListItems=')+len('shopListItems=')
    try: catalogue,_=json.JSONDecoder().raw_decode(block[start:].lstrip())
    except ValueError: raise AdapterError('schema_changed','shopListItems не содержит корректный JSON')
    if not isinstance(catalogue,dict): raise AdapterError('schema_changed','Изменён тип каталога')
    return catalogue

def parse_vkusvill(body):
    catalogue=extract_vkusvill_catalogue(body)
    records=[]
    for value in catalogue.values():
        try:
            if not all(k in value for k in ('ID','LAT','LON','ADDRESS')): raise KeyError()
            lon=float(value['LON']); lat=float(value['LAT'])
            if not isinstance(value['ADDRESS'],str): raise TypeError()
        except (ValueError,TypeError,KeyError): continue
        records.append({'external_id':str(value['ID']),'name':'ВкусВилл','lon':lon,'lat':lat,'categories':['retail'],'categories_raw':{'network':'ВкусВилл'},'address':html.unescape((value.get('CITY','')+', '+value['ADDRESS']).strip(', ')),'opening_hours':None,'website':'https://vkusvill.ru/','source_url':'https://vkusvill.ru/shops/','status_raw':'planned' if value.get('WILL_OPEN') else 'unknown','coordinate_precision':'network store point','source_updated_at':None,'schema_version':'shopListItems/1','adapter_version':'vkusvill/1','extraction_path':'script.shopListItems[ID].LAT/LON'})
    if not records: raise AdapterError('schema_changed','Каталог содержит 0 валидных координат')
    return records
