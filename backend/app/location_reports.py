"""Location report following all 26 sections of example.pdf; immutable source snapshot."""
import hashlib, json, math, statistics
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from uuid import uuid4
from typing import Literal
from urllib.parse import urlparse
from xml.sax.saxutils import escape
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from shapely.geometry import Point, shape
from . import models as m
from .db import read_snapshot, transaction, Session
from .config import settings
from .catalogue import active_places_query, apply_filter, place_dict
from .geoanalysis import projected
from .mvp import classify_poi

router = APIRouter(prefix='/api/location-reports', tags=['Location reports'])
from .categories import Category, LABELS
BUSINESSES = LABELS
TITLES = ['Оценка параметров локации для бизнеса', 'Общая информация о здании', 'Преимущества и недостатки локации', 'Трафик', 'Пешеходный трафик', 'Автомобильный трафик', 'Население', 'Зона охвата', 'Население', 'Пешеходные маршруты до новостроек', 'Средние доходы населения', 'Конкуренция', 'Конкуренты', 'Закрытые точки', 'Тепловая карта конкуренции', 'Интенсивность выручки', 'Инфраструктура', 'Объекты социальной сферы', 'Строящееся жилье', 'Год постройки жилья', 'Объекты реновации', 'Аренда и продажа', 'Аренда коммерческой недвижимости', 'Продажа коммерческой недвижимости', 'Текущие предложения по аренде', 'Текущие предложения по продаже']
MISSING = 'Нет достоверных данных'

class ReportInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    analysis_id: str|None = Field(default=None,max_length=36)
    project_id: str|None = Field(default=None,max_length=36)
    candidate_id: str = Field(max_length=36)
    business_category: Category = Category.PICKUP_POINT
    template: Literal['standard','mobile','combined'] = 'standard'

def safe_url(value):
    if not value: return None
    url = urlparse(str(value))
    return str(value) if url.scheme in ('http','https') and url.hostname and not url.username and not url.password else None

def price_matrix(offers, deal):
    """Exclusive area bins; unknown floor/type never silently assigned to known bins."""
    groups = {}
    for row in offers:
        if row.get('deal_type') != deal: continue
        price = row.get('price_m2_month' if deal=='rent' else 'price_m2')
        area = row.get('area_m2')
        if price is None or not area or not math.isfinite(float(price)): continue
        band = next((f'{a}–{b}' for a,b in ((15,60),(60,120),(120,250),(250,1200)) if a<=area<b or b==1200 and area==b), 'Вне диапазонов')
        raw = row.get('floor')
        try: floor = float(raw); floor = '-1' if floor<0 else '1' if floor==1 else '2+' if floor>=2 else '0'
        except (ValueError,TypeError): floor = 'Не указан'
        key = (str(row.get('property_type') or 'Не указан'),floor,band)
        groups.setdefault(key,[]).append(float(price))
    return [{'type':k[0],'floor':k[1],'area':k[2],'count':len(v),'min':min(v),'median':statistics.median(v),'max':max(v)} for k,v in sorted(groups.items())]

def snapshot(values):
    if values.business_category not in BUSINESSES: raise HTTPException(422,'Выберите поддерживаемый вид бизнеса')
    with read_snapshot() as session:
        analysis = session.get(m.AnalysisRun,values.analysis_id)
        if not analysis: raise HTTPException(404,'Расчёт не найден')
        result = next((r for r in analysis.result.get('candidates',[]) if r['candidate']['id']==values.candidate_id),None)
        if not result: raise HTTPException(422,'Локация отсутствует в выбранном расчёте')
        project = session.get(m.Project,analysis.project_id)
        point = result['candidate']; center = projected(Point(point['lon'],point['lat']),project.analysis_crs)
        query = apply_filter(active_places_query(project.id),lon=point['lon'],lat=point['lat'],radius_m=1000)
        objects = []
        places = session.scalars(query.distinct().limit(20001)).all()
        if len(places)>20000: raise HTTPException(422,'Слишком много объектов в зоне отчёта')
        for place in places:
            row = place_dict(place)
            if row.get('lon') is None or row.get('lat') is None: continue
            row['distance_m'] = round(center.distance(projected(Point(row['lon'],row['lat']),project.analysis_crs)),1)
            row['business'] = classify_poi(row.get('name',''),row.get('categories_raw',{}))['category']
            objects.append(row)
        from .mvp_routes import _project_offers
        _,feed,offers = _project_offers(project.id,session)
        # Broader city price evidence can support an explicit market estimate when
        # no geocoded offer falls within 1 km. Never treat these as local listings.
        from .mvp import normalize_offer,latest_offers,offer_freshness
        from shapely.geometry import box
        city_feed='rostov' if box(39.45,47.10,40.0,47.45).covers(Point(point['lon'],point['lat'])) else 'moskovsky' if box(37.2,55.5,37.55,55.7).covers(Point(point['lon'],point['lat'])) else None
        city_offers=[]
        if city_feed:
            for file in sorted((settings.data_dir/'prepared'/'offers').glob('*.json')):
                if file.stat().st_size>10000000:continue
                payload=json.loads(file.read_text(encoding='utf-8'))
                if payload.get('manifest',{}).get('city',payload.get('city'))!=city_feed:continue
                for row in payload.get('offers',[]):
                    try:city_offers.append(normalize_offer(row))
                    except ValueError:continue
        city_offers=[r for r in latest_offers(city_offers) if r.get('availability') not in ('unavailable','closed','reported_unavailable') and offer_freshness(r)=='recent_observation']
        scoped = []
        for row in offers:
            distance = center.distance(projected(Point(row['lon'],row['lat']),project.analysis_crs))
            if distance<=1000: scoped.append({**row,'distance_m':round(distance,1)})
        datasets = [{'id':d.id,'source_id':d.source_id,'manifest':d.manifest} for d in session.scalars(select(m.DatasetVersion).where(m.DatasetVersion.project_id==project.id,m.DatasetVersion.active.is_(True)))]
        data = {'template':values.template,'template_version':'example-26-mobile-2/1','analysis_id':analysis.id,'candidate':point,'business_category':values.business_category,'business_name':BUSINESSES[values.business_category], 'project_id':project.id,'city':project.city,'crs':project.analysis_crs,'territory':project.territory_geojson,'calculation':result,'analysis_manifest':analysis.manifest,'analysis_date':analysis.created_at.isoformat(),'snapshot_date':datetime.now(ZoneInfo('Europe/Moscow')).isoformat(),'datasets':datasets,'objects':sorted(objects,key=lambda r:r['distance_m']),'offers':scoped,'offer_feeds':feed.get('feeds',[])}
        data['city_market_context']={'scope':city_feed,'offers':city_offers,'price_matrices':{deal:price_matrix(city_offers,deal) for deal in ('rent','sale')},'note':'Городской ориентир для оценки цен; не предложения в радиусе 1 км. У части объявлений координаты не подтверждены.'}
        walks={}
        # Preserve existing independently calculated walks; never substitute circles for isochrones.
        for saved in session.scalars(select(m.AnalysisRun).where(m.AnalysisRun.project_id==project.id).order_by(m.AnalysisRun.created_at.desc()).limit(100)):
            for row in saved.result.get('candidates',[]):
                route=row.get('routing') or {};minutes=route.get('minutes')
                if row['candidate']['id']==point['id'] and route.get('mode')=='pedestrian' and minutes in (5,10) and str(minutes) not in walks and row['candidate'].get('lon')==point.get('lon') and row['candidate'].get('lat')==point.get('lat') and row['candidate'].get('geometry_revision')==point.get('geometry_revision'):
                    walks[str(minutes)]={'analysis_id':saved.id,'created_at':saved.created_at.isoformat(),'population':row.get('population'),'zone':row['zone'],'routing':route}
        data['walking_zones']=walks
    from .research_routes import map_layers, prepared_context
    data['context'] = prepared_context(data['project_id'])
    layers=map_layers(data['project_id'])
    data['construction'] = [f['properties'] for f in layers['construction']['features'] if center.distance(projected(Point(f['geometry']['coordinates']),data['crs']))<=500]
    data['footfall'] = [f['properties'] for f in layers['footfall']['features'] if center.distance(projected(Point(f['geometry']['coordinates']),data['crs']))<=500]
    data['price_matrices'] = {deal:price_matrix(scoped,deal) for deal in ('rent','sale')}
    from shapely.geometry import mapping
    from .geoanalysis import radius_zone
    area=radius_zone(point['lon'],point['lat'],1500,data['crs'])
    data['roads']=[]
    for path in sorted((settings.data_dir/'prepared').glob('*-navigation.json')):
        if path.stat().st_size>20_000_000:continue
        for feature in json.loads(path.read_text(encoding='utf-8')).get('features',[]):
            line=shape(feature['geometry'])
            if line.intersects(area):data['roads'].append({**feature,'geometry':mapping(line.intersection(area))})
    data['population_grid']=None
    population_id=(analysis.manifest.get('population_dataset') or {}).get('id')
    if population_id:
        from .mvp_routes import overlays
        grid=overlays(data['project_id'],population_id)['population']
        grid['features']=[f for f in grid['features'] if shape(f['geometry']).intersects(area)]
        data['population_grid']=grid
    data['note'] = 'Каталог и предложения сняты на дату отчёта; население и зона — из указанного сохранённого расчёта. Отсутствие объектов в каталоге не доказывает их отсутствие на местности.'
    path=settings.data_dir/'published'/'report-inputs'/data['project_id']/(point['id']+'.json')
    if path.is_file():
        geometry=json.loads(path.read_text(encoding='utf-8'))
        if geometry.get('lon')==point['lon'] and geometry.get('lat')==point['lat']:
            data['roads']=geometry['roads'];data['buildings']=geometry['buildings'];data['geometry_manifest']=geometry['manifest']
    from .mobile_report import load_aggregates
    data['mobile_analytics']=load_aggregates(data)
    return data

def font_setup():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    if 'BP' in pdfmetrics.getRegisteredFontNames(): return
    roots = [Path('/usr/share/fonts/truetype/dejavu'),Path('C:/Windows/Fonts')]
    for root in roots:
        normal = root/('DejaVuSans.ttf' if root.name=='dejavu' else 'arial.ttf')
        bold = root/('DejaVuSans-Bold.ttf' if root.name=='dejavu' else 'arialbd.ttf')
        if normal.exists() and bold.exists():
            pdfmetrics.registerFont(TTFont('BP',str(normal)));pdfmetrics.registerFont(TTFont('BP-Bold',str(bold)));return
    raise RuntimeError('Нужен шрифт с поддержкой кириллицы: DejaVu Sans или Arial')

def fmt(value):
    if value is None: return MISSING
    if isinstance(value,(float,int)): return f'{value:,.1f}'.rstrip('0').rstrip('.').replace(',',' ').replace('.',',')
    return str(value)

def source_label(row):
    labels={'osm':'OpenStreetMap','yandex_browser':'Яндекс Карты','vkusvill':'ВкусВилл','overture':'Overture','alltheplaces':'AllThePlaces'}
    values=[str(s.get('source_id','Источник') if isinstance(s,dict) else s) for s in (row.get('sources') or [row.get('source_id','')])]
    return ', '.join(labels.get(value,value) for value in values)

def render_pdf(data, path):
    if data.get('estimates'):
        from .estimated_report_pdf import render
        return render(data,path)
    from reportlab.pdfgen import canvas
    from reportlab.lib.colors import HexColor, Color
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, Table, TableStyle
    font_setup()
    width,height = 960,540
    c = canvas.Canvas(str(path),pagesize=(width,height))
    c.setTitle('Оценка локации: '+data['candidate']['name']);c.setAuthor('Bestplaces')
    style = ParagraphStyle('body',fontName='BP',fontSize=10,leading=15,textColor=HexColor('#243748'))
    small = ParagraphStyle('small',parent=style,fontSize=8,leading=11)
    left,top,bottom = 202,444,65
    page_no = 0

    def paragraph(text,x=left,y=None,w=725,small_text=False):
        nonlocal top
        y = top if y is None else y
        p = Paragraph(escape(str(text)).replace('\n','<br/>'),small if small_text else style)
        _,h = p.wrap(w,400);p.drawOn(c,x,y-h)
        if x==left: top = y-h-12
        return h

    def page(index, continuation=False):
        nonlocal top,page_no
        if page_no: c.showPage()
        page_no += 1;top = 444
        c.setFillColor(HexColor('#f1f5f8'));c.rect(0,0,180,height,fill=1,stroke=0)
        c.setFont('BP-Bold',17);c.setFillColor(HexColor('#22766e'));c.drawString(20,510,'bestplaces')
        y=480
        for j,title in enumerate(TITLES[1:]):
            p=Paragraph(escape(title),ParagraphStyle('nav',fontName='BP-Bold' if j+1==index else 'BP',fontSize=6.5,leading=8,textColor=HexColor('#22766e') if j+1==index else HexColor('#576a7e')))
            _,h=p.wrap(145,100);p.drawOn(c,20,y-h);y-=h+7
        heading=TITLES[index]+(' · продолжение' if continuation else '')
        if index==14: heading+=' · '+data['business_name']
        p=Paragraph(escape(heading),ParagraphStyle('heading',fontName='BP-Bold',fontSize=23,leading=27,textColor=HexColor('#22766e')))
        _,h=p.wrap(730,90);p.drawOn(c,left,503-h);top=min(top,491-h)
        c.setFont('BP',7);c.setFillColor(HexColor('#576a7e'))
        address=str(data['candidate'].get('address') or data['candidate']['name'])
        c.drawString(left,32,address[:110]);c.drawRightString(width-25,32,f'{page_no} · {data["snapshot_date"][:10]}')
        c.drawString(left,20,'© OpenStreetMap contributors · Источники и полные таблицы сохранены в snapshot.json')

    def table(headers,rows,index,widths=None):
        nonlocal top
        if not rows: paragraph('Нет найденных записей в доступных источниках. Полнота покрытия неизвестна.');return
        widths=widths or [725/len(headers)]*len(headers)
        cells=[[Paragraph(escape(str(v if v is not None else 'Нет данных')),small) for v in row] for row in [headers,*rows]]
        t=Table(cells,colWidths=widths,repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),HexColor('#dcefe9')),('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,-1),.3,HexColor('#d7e0e6')),('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),6),('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)]))
        while t:
            parts=t.split(725,top-bottom)
            if not parts: page(index,True);continue
            first=parts[0];_,h=first.wrap(725,top-bottom);first.drawOn(c,left,top-h);top-=h+12
            if len(parts)>1:t=parts[1];page(index,True)
            else:t=None

    def map_plot(points, radius=500, zone=None, density=False, population=False):
        nonlocal top
        x,y,w,h=left,83,725,min(310,top-100)
        c.saveState()
        clipping=c.beginPath();clipping.rect(x,y,w,h);c.clipPath(clipping,stroke=0)
        c.setFillColor(HexColor('#f3f7f8'));c.roundRect(x,y,w,h,10,fill=1,stroke=0)
        center=projected(Point(data['candidate']['lon'],data['candidate']['lat']),data['crs']);scale=min(w,h)*.42/radius
        def xy(lon,lat):
            p=projected(Point(lon,lat),data['crs']);return x+w/2+(p.x-center.x)*scale,y+h/2+(p.y-center.y)*scale
        c.setStrokeColor(HexColor('#b8c7cf'));c.setLineWidth(1.4)
        for feature in data.get('roads',[]):
            line=shape(feature['geometry'])
            lines=[line] if line.geom_type=='LineString' else list(line.geoms) if line.geom_type=='MultiLineString' else []
            for road in lines:
                p=c.beginPath()
                for i,(lon,lat) in enumerate(road.coords):
                    a,b=xy(lon,lat);p.moveTo(a,b) if i==0 else p.lineTo(a,b)
                c.drawPath(p)
        c.setStrokeColor(HexColor('#d1e0e6'));c.setLineWidth(.3)
        for n in range(-2,3):c.line(x+w/2+n*radius*scale/2,y,x+w/2+n*radius*scale/2,y+h)
        c.setStrokeColor(HexColor('#22766e'));c.circle(x+w/2,y+h/2,radius*scale,fill=0,stroke=1)
        if population:
            features=(data.get('population_grid') or {}).get('features',[])
            maximum=max([f['properties'].get('people',0) for f in features],default=1) or 1
            for feature in features:
                value=feature['properties'].get('people')
                if value is None:continue
                geometry=shape(feature['geometry']);polygons=[geometry] if geometry.geom_type=='Polygon' else list(geometry.geoms)
                for polygon in polygons:
                    p=c.beginPath()
                    for i,(lon,lat) in enumerate(polygon.exterior.coords):
                        a,b=xy(lon,lat);p.moveTo(a,b) if i==0 else p.lineTo(a,b)
                    p.close();c.setFillColor(Color(.87,.36,.23,alpha=.1+.65*value/maximum));c.drawPath(p,fill=1,stroke=0)
                    a,b=xy(polygon.centroid.x,polygon.centroid.y)
                    if x+25<a<x+w-25 and y+30<b<y+h-25:
                        c.setFont('BP',8);c.setFillColor(HexColor('#243748'));c.drawCentredString(a,b,fmt(value))
        if zone:
            geometry=shape(zone)
            for polygon in ([geometry] if geometry.geom_type=='Polygon' else geometry.geoms):
                p=c.beginPath()
                for ring in [polygon.exterior,*polygon.interiors]:
                    coords=list(ring.coords)
                    for i,(lon,lat) in enumerate(coords):
                        a,b=xy(lon,lat);p.moveTo(a,b) if i==0 else p.lineTo(a,b)
                    p.close()
                c.setFillColor(Color(.22,.67,.56,alpha=.12));c.drawPath(p,fill=1,stroke=1)
        if density:
            counts=Counter()
            for r in points:
                p=projected(Point(r['lon'],r['lat']),data['crs']);counts[(math.floor((p.x-center.x)/150),math.floor((p.y-center.y)/150))]+=1
            maximum=max(counts.values(),default=1)
            for (a,b),count in counts.items():
                sx=x+w/2+a*150*scale;sy=y+h/2+b*150*scale
                if sx<x or sy<y or sx+150*scale>x+w or sy+150*scale>y+h:continue
                c.setFillColor(Color(.87,.36,.23,alpha=.15+.7*count/maximum));c.rect(sx,sy,150*scale,150*scale,fill=1,stroke=0)
                c.setFillColor(HexColor('#243748'));c.setFont('BP',8);c.drawCentredString(sx+75*scale,sy+75*scale,str(count))
        else:
            for n,r in enumerate(points):
                if r.get('lon') is None or r.get('lat') is None:continue
                a,b=xy(r['lon'],r['lat'])
                if not x+8<a<x+w-8 or not y+8<b<y+h-8:continue
                c.setFillColor(HexColor('#39a991'));c.circle(a,b,4,fill=1,stroke=0)
        c.setFillColor(HexColor('#2563eb'));c.circle(x+w/2,y+h/2,6,fill=1,stroke=0)
        c.setFont('BP',8);c.setFillColor(HexColor('#576a7e'));c.drawString(x+12,y+12,f'Схема · север сверху · радиус {radius} м · синяя точка — локация')
        if density or population:
            label='Модельное население, человек на полную ячейку 500 м' if population else 'Количество найденных объектов на ячейку 150 м'
            c.drawString(x+12,y+h-17,label)
            for n in range(10):
                c.setFillColor(Color(.87,.36,.23,alpha=.15+.7*n/9));c.rect(x+w-150+n*10,y+h-21,10,10,fill=1,stroke=0)
            c.setFillColor(HexColor('#576a7e'));c.drawString(x+w-160,y+h-33,'Мин');c.drawString(x+w-70,y+h-33,'Макс')
        c.restoreState()
        top=y-10

    objects=data['objects'];near=[r for r in objects if r['distance_m']<=500]
    matches=lambda r:r.get('business')==data['business_category'] or data['business_category'] in r.get('categories',[])
    competitors=[r for r in near if matches(r) and r.get('status_raw') not in ('closed','reported_unavailable','permanently_closed')]
    closed=[r for r in near if matches(r) and r.get('status_raw') in ('closed','reported_unavailable','permanently_closed')]
    social=[r for r in objects if r['distance_m']<=300 and any(v in ('education','health','healthcare','transport','public_transport','social') for v in r.get('categories',[]))]
    fields=data['candidate'].get('properties') or {}
    for index in (range(26) if data.get('template')!='mobile' else []):
        page(index)
        if index==0:
            paragraph('Вид бизнеса: '+data['business_name']);paragraph('Адрес: '+(data['candidate'].get('address') or data['candidate']['name']));paragraph('Дата отчёта: '+data['snapshot_date'][:10]);paragraph('Дата расчёта: '+data['analysis_date'][:10]);paragraph(data['note']);paragraph('Все разделы образца сохранены. Неизвестные показатели обозначены явно; оценки населения не являются числом домохозяйств.')
        elif index==1:
            rows=[['Адрес',data['candidate'].get('address') or MISSING]]+[[label,fields.get(key,MISSING)] for key,label in [('cadastral_number','Кадастровый номер'),('building_use','Вид использования'),('building_type','Тип дома'),('construction_year','Год постройки'),('floors','Этажей'),('entrances','Входов'),('lifts','Лифтов'),('foundation','Фундамент'),('walls','Стены'),('heating','Отопление'),('electricity','Электричество'),('hot_water','Горячая вода'),('water','Холодная вода'),('sewerage','Канализация'),('gas','Газ'),('ventilation','Вентиляция'),('fire_system','Пожарная система'),('land_area_m2','Площадь земли'),('parking_area_m2','Площадь парковки')]]
            table(['Параметр','Значение'],rows,index)
        elif index==2:
            paragraph(f'Найдено конкурентов в радиусе 500 м: {len(competitors)}. Это число записей каталога, полнота реального мира неизвестна.')
            paragraph('Потенциальные точки притяжения в радиусе 300 м: '+str(len(social)))
            paragraph('Новостройки в радиусе 500 м: '+str(len(data['construction'])))
            paragraph('Преимущества и недостатки по измеренной проходимости, доходам семей и рыночным средним: '+MISSING+'. Без этих данных инвестиционная рекомендация не сформирована.')
        elif index in (3,4,5):
            paragraph('Измеренный пешеходный поток, чел./час: '+MISSING+'. Автомобильный поток, машин/час: '+MISSING+'.')
            paragraph('Плотность организаций показывает точки притяжения и не заменяет измерения потока. В отчёт не переносится коммерческая модель трафика из образца.')
            if index==3 and data.get('footfall'):
                table(['Точка измерения','Начало','Конец','Чел./час за интервал','Источник'],[[r.get('observation_id'),r.get('start'),r.get('end'),fmt(r['rate_per_minute']*60) if r.get('rate_per_minute') is not None else MISSING,r.get('source')] for r in data['footfall']],index)
            if index==4:map_plot(near,density=True)
            elif index==5:map_plot([r for r in near if r.get('categories_raw',{}).get('amenity')=='parking'])
        elif index==6:
            paragraph('Зона охвата и модельное население берутся из сохранённого расчёта. Домохозяйства, население и сотрудники бизнес-центров — разные показатели. Разбиение по семьям и средний бюджет семьи отсутствуют.')
            paragraph('Изохроны 5 и 10 минут доступны после отдельных пеших расчётов; круг 500 м не выдаётся за пешую доступность.')
        elif index==7:
            r=data['calculation'];population=r.get('population') or {}
            walks=data.get('walking_zones',{})
            walk_pop=lambda minutes,key:fmt(((walks.get(str(minutes)) or {}).get('population') or {}).get(key))
            table(['Показатель','5 мин пешком','10 мин пешком','Выбранная зона'],[['Сданные домохозяйства',MISSING,MISSING,MISSING],['Строящееся жильё, квартир',MISSING,MISSING,MISSING],['Средний бюджет семьи',MISSING,MISSING,MISSING],['Сотрудников БЦ',MISSING,MISSING,MISSING],['Модельное население, человек',walk_pop(5,'people'),walk_pop(10,'people'),fmt(population.get('people'))],['Год модели',walk_pop(5,'year'),walk_pop(10,'year'),fmt(population.get('year'))]],index)
            paragraph('Выбранная зона: '+str(r.get('zone_kind'))+'. Пешие зоны — из последних сохранённых расчётов этого адреса; их даты и графы указаны в снимке. Охват растра выбранной зоны: '+fmt(population.get('valid_coverage_fraction')),small_text=True)
            map_plot([],radius=int(r.get('radius_m') or 500),zone=r.get('zone'))
        elif index==8:
            paragraph('Домохозяйства по ячейкам: '+MISSING+'. Модельное население выбранной зоны: '+fmt((data['calculation'].get('population') or {}).get('people'))+' человек. Население не преобразуется в семьи без источника.')
            paragraph('Цветовые ячейки: модельное население, человек; '+str((data.get('population_grid') or {}).get('year') or 'год неизвестен')+'. Цвет не показывает типы семей.',small_text=True)
            map_plot([],zone=data['calculation'].get('zone'),population=True)
        elif index in (9,18):
            paragraph('Публичные сведения о новостройках в радиусе 500 м. Пешеходные маршруты до остановок не рассчитаны; расстояние по прямой не является маршрутом.')
            rows=[[r.get('name'),r.get('commissioning_date'),r.get('planned_flats'),fmt(projected(Point(r['lon'],r['lat']),data['crs']).distance(projected(Point(data['candidate']['lon'],data['candidate']['lat']),data['crs']))),MISSING] for r in data['construction']]
            table(['ЖК','Год сдачи','Квартир','По прямой, м','По дорогам, м'],rows,index)
        elif index==10:
            paragraph('Средний доход домохозяйства по кварталам: '+MISSING+'. Региональные показатели не распределяются по ячейкам без модели.')
            paragraph('Демографический контекст и источники: '+', '.join(str(r.get('source') or r.get('region') or 'Региональные сведения') for r in data['context'] if r.get('kind')=='demography'))
            regional=[r for context in data['context'] if context.get('kind')=='demography' for r in context.get('rows',[])]
            table(['Показатель','Значение','Единица','Период','Территория'],[[r.get('name'),fmt(r.get('value')),r.get('unit'),r.get('period'),r.get('territory_name') or r.get('territorial_level')] for r in regional],index)
        elif index==11:
            paragraph('Конкуренты выбираются по виду бизнеса: '+data['business_name']+'. Уверенно объединённые межисточниковые дубли считаются одной организацией; неоднозначные совпадения остаются раздельными.')
            paragraph('Закрытые точки отражаются только при явном статусе источника. Тепловая карта показывает количество найденных конкурентов в ячейке 150 м. Кассовые показатели отсутствуют.')
        elif index in (12,13,17):
            rows=competitors if index==12 else closed if index==13 else social
            paragraph(('Радиус 300 м.' if index==17 else 'Радиус 500 м.')+' Расстояния по прямой в метрическом CRS; маршрутные расстояния не рассчитаны.')
            table(['Название','Адрес','По прямой, м','По дорогам, м','Источник'],[[r.get('name'),r.get('address'),fmt(r['distance_m']),MISSING,source_label(r)] for r in rows],index,[175,230,80,95,145])
        elif index==14:
            paragraph('Число найденных конкурентов в квадратной ячейке 150×150 м. Это плотность каталога; полнота источников неизвестна.')
            map_plot(competitors,density=True)
        elif index==15:
            paragraph('Кассовая статистика ККТ по территории не подключена.')
            table(['Категория','Значение'],[[v,MISSING] for v in ['Количество ККТ','Интенсивность выручки','Средний чек','Доля безналичных платежей']],index)
        elif index==16:
            paragraph('Объекты социальной сферы и остановки — точки притяжения. Новостройки основаны на публичных источниках. Возраст зданий и программа реновации выводятся только при наличии подтверждённых сведений.')
            map_plot(social)
        elif index in (19,20):
            paragraph(('Средний год постройки жилья по ячейкам' if index==19 else 'Объекты программы реновации в радиусе 500 м')+': '+MISSING+'. Отсутствие подключённого набора не означает отсутствие зданий или объектов реновации.')
        elif index==21:
            paragraph('Статистика предложений в радиусе 1 км. Цены аренды — руб./м²/месяц, продажи — руб./м². Используется доступный текущий каталог; архив за шесть месяцев отсутствует.')
            paragraph('НДС, эксплуатационные и коммунальные расходы не считаются включёнными без сведений объявления. Неизвестные этаж и тип выделяются отдельными группами. Объявление не подтверждает доступность помещения на момент обращения.')
        elif index in (22,23):
            deal='rent' if index==22 else 'sale'
            paragraph('Радиус 1 км · '+('руб./м²/месяц' if deal=='rent' else 'руб./м²')+' · текущие предложения; архив за 6 месяцев не подключён.')
            rows=data['price_matrices'][deal]
            table(['Тип помещения','Этаж','Площадь, м²','N','Мин','Медиана','Макс'],[[r['type'],r['floor'],r['area'],r['count'],fmt(r['min']),fmt(r['median']),fmt(r['max'])] for r in rows],index)
        elif index in (24,25):
            deal='rent' if index==24 else 'sale';rows=[r for r in data['offers'] if r['deal_type']==deal and r['distance_m']<=300]
            paragraph('Объявления в радиусе 300 м. Ссылки кликабельны. Дата наблюдения не гарантирует актуальную доступность.')
            table(['Адрес','Источник','Тип','Этаж','Площадь, м²','Цена за м²','Дата'],[[r.get('address'),r.get('source'),r.get('property_type'),r.get('floor'),fmt(r.get('area_m2')),fmt(r.get('price_m2_month' if deal=='rent' else 'price_m2')),str(r.get('observed_at') or MISSING)[:24]] for r in rows],index,[210,85,100,45,75,85,125])
            for r in rows:
                url=safe_url(r.get('source_url'))
                if not url:continue
                if top<90:page(index,True)
                p=Paragraph('<link href="'+escape(url,{'"':'&quot;'})+'" color="#22766e">'+escape(str(r.get('address') or r.get('name') or 'Открыть объявление'))+'</link>',small);_,h=p.wrap(725,100);p.drawOn(c,left,top-h);top-=h+5
    if data.get('template') in ('mobile','combined'):
        from .mobile_report import render_pages
        render_pages(c,data,start_page=page_no)
    c.save()

def publish(data):
    if not data.get('preparation_job_id') or not data.get('estimates'):raise ValueError('Отчёт не прошёл подготовку данных; создание пустого PDF запрещено')
    identity=str(uuid4());folder=settings.data_dir/'reports'/identity;folder.mkdir(parents=True)
    try:
        render_pdf(data,folder/'report.pdf')
        data['pdf_sha256']=hashlib.sha256((folder/'report.pdf').read_bytes()).hexdigest()
        (folder/'snapshot.json').write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        with transaction() as session:
            session.add(m.ReportSnapshot(id=identity,analysis_id=data['analysis_id'],files={n:str((folder/n).relative_to(settings.data_dir)) for n in ('report.pdf','snapshot.json')}))
    except Exception:
        # No database record is exposed until both immutable files are ready.
        raise
    mobile_titles=['Демография и поведенческие характеристики','Траты на территории']
    titles=['Оценка параметров локации','Общая информация и здание','Преимущества, конкуренты и инфраструктура','Проходимость: расчётный сценарий','Население и зоны охвата','Тепловые карты населения и конкуренции','Демографический контекст и доходы','Строительство и социальная инфраструктура','Аренда и продажа','Методика и источники'] if data.get('estimates') else TITLES
    return {'id':identity,'analysis_id':data['analysis_id'],'files':{n:f'/api/reports/{identity}/{n}' for n in ('report.pdf','snapshot.json')},'preview_url':f'/api/location-reports/{identity}/preview','sections':(titles if data['template']!='mobile' else [])+(mobile_titles if data['template']!='standard' else [])}

@router.post('',status_code=202)
def create(values:ReportInput):
    from .jobs import enqueue
    with transaction() as session:
        point=session.get(m.Candidate,values.candidate_id)
        if not point or (point.properties or {}).get('deleted_at'):raise HTTPException(404,'Локация не найдена')
        if values.project_id and values.project_id!=point.project_id:raise HTTPException(422,'Локация принадлежит другому проекту')
        if values.analysis_id:
            analysis=session.get(m.AnalysisRun,values.analysis_id)
            if not analysis or analysis.project_id!=point.project_id or not any(r['candidate']['id']==point.id for r in analysis.result.get('candidates',[])):raise HTTPException(422,'Локация отсутствует в выбранном расчёте')
        if values.business_category not in BUSINESSES:raise HTTPException(422,'Выберите поддерживаемый вид бизнеса')
        project=session.get(m.Project,point.project_id)
        # Reuse a still-running request after a double click or a browser reload.
        from .catalogue import revision_fingerprint
        config={**values.model_dump(),'project_id':point.project_id,'analysis_crs':project.analysis_crs,'candidate_revision':point.revision,'catalogue_revision':revision_fingerprint(session,point.project_id)}
        fingerprint=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()
        session.execute(__import__('sqlalchemy').text('SELECT pg_advisory_xact_lock(hashtext(:key))'),{'key':'report:'+fingerprint})
        existing=session.scalar(select(m.JobRun).where(m.JobRun.kind=='report_prepare',m.JobRun.project_id==point.project_id,m.JobRun.config['input_fingerprint'].astext==fingerprint,m.JobRun.state.in_(['queued','running','waiting_retry'])))
        if existing:return {'job_id':existing.id,'state':existing.state}
        config.update(input_fingerprint=fingerprint,request_key='report:'+fingerprint+':'+str(int(m.now().timestamp()//300)))
    job=enqueue('report_prepare',config,point.project_id)
    return {'job_id':job.id,'state':job.state}

@router.get('/preparations/{job_id}')
def preparation(job_id:str):
    with Session() as session:
        job=session.get(m.JobRun,job_id)
        if not job or job.kind!='report_prepare':raise HTTPException(404,'Подготовка отчёта не найдена')
        return {'id':job.id,'project_id':job.project_id,'parameters':{k:job.config.get(k) for k in ('candidate_id','business_category','template')},'state':job.state,'progress':job.progress,'result':job.result,'last_error':job.last_error}

@router.get('/{report_id}/preview')
def preview(report_id:str):
    with Session() as session:
        report=session.get(m.ReportSnapshot,report_id)
        if not report or 'report.pdf' not in report.files:raise HTTPException(404,'PDF не найден')
        path=(settings.data_dir/report.files['report.pdf']).resolve()
        if not path.is_relative_to((settings.data_dir/'reports').resolve()) or not path.is_file():raise HTTPException(404,'PDF не найден')
    return FileResponse(path,media_type='application/pdf',headers={'Content-Disposition':'inline; filename="report.pdf"'})

@router.get('')
def completed_reports(project_id:str):
    result=[]
    with Session() as session:
        rows=session.scalars(select(m.ReportSnapshot).join(m.AnalysisRun,m.ReportSnapshot.analysis_id==m.AnalysisRun.id).where(m.AnalysisRun.project_id==project_id).order_by(m.ReportSnapshot.created_at.desc()).limit(100))
        for row in rows:
            if 'report.pdf' not in row.files or 'snapshot.json' not in row.files:continue
            path=(settings.data_dir/row.files['snapshot.json']).resolve()
            if not path.is_relative_to((settings.data_dir/'reports').resolve()) or not path.is_file():continue
            data=json.loads(path.read_text(encoding='utf-8'))
            if not data.get('preparation_job_id') or not data.get('estimates'):continue
            result.append({'id':row.id,'analysis_id':row.analysis_id,'files':{n:f'/api/reports/{row.id}/{n}' for n in row.files},'name':data['candidate']['name'],'template':data['template'],'prepared_at':data['snapshot_date']})
    return result
