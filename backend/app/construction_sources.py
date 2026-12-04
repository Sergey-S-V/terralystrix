"""Bounded public construction-card discovery, with scope and provenance checks."""
import hashlib,json,math,re,time
from datetime import datetime
from urllib.parse import urlparse
from bs4 import BeautifulSoup
from shapely.geometry import Point,shape
from .adapters import fetch
from .config import settings
from .automatic_sources import fresh

DOM='xn--80az8a.xn--d1aqf.xn--p1ai'
VERSION='public-construction/2'
SEEDS={
 'moskovsky':[
  f'https://{DOM}/сервисы/каталог-новостроек/объект/57808',
  'https://client.absgroup.ru/project/pervyi-moskovskii',
  'https://www.realestate.ru/novostroyka/pervyy-moskovskiy-f-7-2-k-3-968/',
  'https://www.realestate.ru/novostroyka/pervyy-moskovskiy-11f-k-5-1016/'],
 'rostov':[f'https://{DOM}/сервисы/каталог-новостроек/объект/58918','https://smu1rostov.ru/'],
}


def parse_card(body,url,observed):
    if urlparse(url).hostname!='www.realestate.ru':raise ValueError('Нет проверенного адаптера для этой страницы')
    soup=BeautifulSoup(body.decode('utf-8'),'html.parser');pairs={}
    for pair in soup.select('.NewbuildGeneralPair'):
        label,value=pair.select_one('span'),pair.select_one('b')
        if label and value:
            key=label.get_text(' ',strip=True);text=value.get_text(' ',strip=True)
            if key in pairs and pairs[key]!=text:raise ValueError('Конфликт характеристик корпуса')
            pairs[key]=text
    if pairs.get('Тип объекта')!='Многоквартирный дом':raise ValueError('Не многоквартирный дом')
    count=str(pairs.get('Количество квартир','')).replace(' ','')
    if not count.isdigit() or not 0<int(count)<10000:raise ValueError('Нет однозначного числа квартир')
    date=datetime.strptime(pairs.get('Дата сдачи',''),'%d.%m.%Y').date().isoformat()
    declaration=datetime.strptime(pairs.get('Последнее обновление проектной декларации',''),'%d.%m.%Y').date()
    observed_date=datetime.fromisoformat(observed.replace('Z','+00:00')).date()
    if not 0<=(observed_date-declaration).days<=180:raise ValueError('Публикация декларации устарела или имеет будущую дату')
    nodes=soup.select('script.NewbuildMapData[type="application/json"]')
    if len(nodes)!=1:raise ValueError('Нет однозначной карты корпуса')
    building=json.loads(nodes[0].get_text())['building'];lon=float(building['longitude']);lat=float(building['latitude'])
    if not math.isfinite(lon) or not math.isfinite(lat) or not -180<=lon<=180 or not -90<=lat<=90:raise ValueError('Неверная координата')
    title=soup.select_one('h1')
    return {'key':'realestate:'+urlparse(url).path.rstrip('/').rsplit('-',1)[-1],
       'name':title.get_text(' ',strip=True) if title else building['name'],'address':building.get('address'),
       'lon':lon,'lat':lat,'planned_flats':int(count),'commissioning_date':date,
       'declaration_updated_at':declaration.isoformat(),
       'status':'planned_secondary_source','source':'REALESTATE.RU — публичная карточка корпуса',
       'source_url':url,'observed_at':observed,'source_sha256':hashlib.sha256(body).hexdigest(),
       'coordinate_source':'public building map; not verified entrance','quality_status':'secondary_single_source',
       'date_meaning':'Заявленная дата сдачи каталога, не подтверждённое разрешение на ввод'}


def refresh(project,slug):
    from .research_routes import latest,save
    existing=latest(project.id,'construction_public')
    check=settings.data_dir/'prepared'/'research'/project.id/'construction-source-check.json'
    try:previous=json.loads(check.read_text(encoding='utf-8'))
    except (ValueError,OSError):previous={}
    if previous.get('parser_version')==VERSION and previous.get('project_revision')==project.revision and fresh(previous,1 if previous.get('records') else 1/24):return {**previous,'reused':True}
    started=time.monotonic();attempts=[];rows=[];territory=shape(project.territory_geojson)
    from urllib.parse import urljoin
    queue=list(SEEDS.get(slug,[]));seen=set()
    while queue and len(seen)<12:
        url=queue.pop(0)
        if url in seen:continue
        seen.add(url)
        remaining=40-(time.monotonic()-started)
        if remaining<1:break
        try:
            body,meta=fetch(url,{DOM,'client.absgroup.ru','smu1rostov.ru','www.realestate.ru'},max_bytes=2_000_000,max_seconds=min(8,remaining))
            # Discover further cards through observed links, rather than guessed IDs.
            discovered=[]
            for a in BeautifulSoup(body.decode('utf-8',errors='replace'),'html.parser').select('a[href]'):
                link=urljoin(url,a['href']);parsed=urlparse(link)
                if parsed.hostname=='www.realestate.ru' and parsed.scheme=='https' and not parsed.query and not parsed.fragment and re.fullmatch(r'/novostroyka/[^/]+-\d+/?',parsed.path):
                    if link not in seen and link not in queue:discovered.append(link)
            queue.extend(discovered[:12])
            row=parse_card(body,url,meta['observed_at'])
            if not territory.covers(Point(row['lon'],row['lat'])):raise ValueError('Корпус вне рабочей зоны')
            rows.append(row)
            path=settings.data_dir/'raw'/'construction-public'/(row['source_sha256']+'.html')
            path.parent.mkdir(parents=True,exist_ok=True)
            if not path.exists():path.write_bytes(body)
            elif hashlib.sha256(path.read_bytes()).hexdigest()!=row['source_sha256']:raise ValueError('Повреждён архив исходной страницы')
            attempts.append({'url':url,'status':'validated','name':row['name'],'planned_flats':row['planned_flats'],'commissioning_date':row['commissioning_date']})
        except Exception as error:attempts.append({'url':url,'status':'rejected','reason':'Автоматический доступ отклонён; проверяется резервный источник' if getattr(error,'kind',None)=='access_required' else str(error)[:250]})
    if rows:
        # Preserve records absent from a bounded refresh without rejuvenating their dates.
        freshkeys={row['key'] for row in rows}
        retained=[row for row in (existing or {}).get('data',[]) if row.get('key') not in freshkeys]
        save(project.id,'construction_public',[*retained,*rows],'Автоматические публичные карточки строительства')
    from .models import now
    result={'parser_version':VERSION,'status':'available' if rows else 'unavailable','project_revision':project.revision,'records':len(rows),'attempts':attempts,'observed_at':now().isoformat(),'previous_version_preserved':True,'discovery_bounded':True,'remaining_discovered_cards':len(queue)}
    from uuid import uuid4
    check.parent.mkdir(parents=True,exist_ok=True);temp=check.with_suffix('.'+uuid4().hex+'.pending');temp.write_text(json.dumps(result,ensure_ascii=False),encoding='utf-8');temp.replace(check)
    return result
