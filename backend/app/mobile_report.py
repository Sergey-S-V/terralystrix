"""Two-page aggregate operator report. No inferred demographics or synthetic spending."""
import hashlib, json, math
from pathlib import Path
from datetime import date
from xml.sax.saxutils import escape
from shapely.geometry import Point, shape
from .config import settings
from .geoanalysis import projected

TITLES=['Демография и поведенческие характеристики','Траты на территории']
GROUPS={'gender':['Мужчины','Женщины'], 'age':['До 18','От 18 до 25','От 25 до 35','От 35 до 45','От 45 до 55','От 55 до 65','От 65'], 'interests':['Техника для дома','Еда и развлечения','Финансовые услуги','Путешествия','Здоровье'], 'visitor_types':['Трудовые мигранты','Туристы','Иностранцы'], 'income':['До 30 тыс. руб.','От 30 до 50 тыс. руб.','От 50 до 70 тыс. руб.','От 70 до 100 тыс. руб.','От 100 тыс. руб.']}

def validate_aggregates(raw,territory):
    if raw.get('schema_version')!='mobile-aggregates/1' or not str(raw.get('source','')).strip():raise ValueError('Нужны версия mobile-aggregates/1 и источник агрегатов')
    start=date.fromisoformat(raw['period_start']);end=date.fromisoformat(raw['period_end'])
    if end<start:raise ValueError('Некорректный период операторских агрегатов')
    cells=raw.get('cells',[])
    if not isinstance(cells,list) or len(cells)>2000:raise ValueError('Лимит операторских ячеек: 2000')
    seen=set();result=[]
    for row in cells:
        key=str(row['cell_id'])
        if key in seen:raise ValueError('Повторяющийся ID операторской ячейки')
        seen.add(key);geometry=shape(row['geometry'])
        if geometry.geom_type not in ('Polygon','MultiPolygon') or not geometry.is_valid or geometry.is_empty:raise ValueError('Некорректный полигон операторской ячейки')
        if not territory.intersects(geometry):continue
        for field in ('residents','workers','average_check_rub'):
            value=row.get(field)
            if value is not None and (isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0):raise ValueError('Некорректное значение '+field)
        for group in (*GROUPS,'receipt_shares','revenue_shares'):
            metrics=row.get(group,{})
            if not isinstance(metrics,dict) or len(metrics)>30:raise ValueError('Некорректный набор '+group)
            for name,value in metrics.items():
                if len(str(name))>120 or (value is not None and (isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0 or (group!='visitor_types' and value>100))):raise ValueError('Некорректное значение '+group)
            total=sum(v for v in metrics.values() if v is not None)
            if group in ('gender','age','income','receipt_shares','revenue_shares') and total>100.5:raise ValueError('Доли превышают 100%: '+group)
        result.append(row)
    return {**raw,'cells':result}

def load_aggregates(data):
    # This is a provider connector boundary, not an invitation to collect individual subscriber data.
    root=(settings.data_dir/'published'/'mobile-analytics').resolve()
    path=(root/(data['project_id']+'.json')).resolve()
    missing={'status':'unavailable','cells':[],'reason':'Агрегированные данные мобильного оператора и территориальных трат не подключены.'}
    if not path.is_relative_to(root) or not path.is_file():return missing
    if path.stat().st_size>10_000_000:raise ValueError('Операторский набор превышает 10 МБ')
    body=path.read_bytes();raw=validate_aggregates(json.loads(body),shape(data['territory']))
    return {**raw,'status':'available' if raw['cells'] else 'no_data','sha256':hashlib.sha256(body).hexdigest()}

def render_pages(c,data,start_page=0,canvas_has_content=True):
    from reportlab.lib.colors import HexColor,Color
    from reportlab.platypus import Paragraph
    from reportlab.lib.styles import ParagraphStyle
    from .location_reports import TITLES as BASE,fmt
    operator=data.get('mobile_analytics') or {'status':'unavailable','cells':[]}
    center=Point(data['candidate']['lon'],data['candidate']['lat']);metric=projected(center,data['crs'])
    cells=[r for r in operator.get('cells',[]) if projected(shape(r['geometry']),data['crs']).distance(metric)<=1000]
    central_cells=[r for r in cells if shape(r['geometry']).covers(center)]
    central=central_cells[0] if len(central_cells)==1 else {}
    estimated=operator.get('status')=='estimated'
    if estimated and not central:
        estimates=data['estimates'];central={'gender':estimates['regional_gender'],'age':estimates['regional_age'],'income':estimates['modeled_income'],'category_supply_shares':estimates['category_supply_shares'],'visitor_types':{}}
    colors=['#39b98c','#5661d0','#efbd42','#e66764','#ad59c9','#29a8b8','#ed9038']

    def text(value,x,y,w,size=9,color='#243748',bold=False):
        p=Paragraph(escape(str(value)).replace('\n','<br/>'),ParagraphStyle('mobile',fontName='BP-Bold' if bold else 'BP',fontSize=size,leading=size+3,textColor=HexColor(color)))
        _,h=p.wrap(w,200);p.drawOn(c,x,y-h);return h

    def card(title,key,x,y,w,h,labels=None,donut=False,suffix='%'):
        c.setFillColor(HexColor('#f1f5f8'));c.roundRect(x,y,w,h,8,fill=1,stroke=0)
        text(title,x+10,y+h-8,w-20,9,'#22766e',True)
        if key=='scenario':return
        metrics=central.get(key) or {};labels=labels or list(metrics)[:5] or ['Нет данных по категориям']
        if donut and any(v is not None for v in metrics.values()):
            cx,cy=x+30,y+h/2-5;angle=90;total=sum(v or 0 for v in metrics.values())
            for i,value in enumerate(metrics.values()):
                if not value or not total:continue
                delta=360*value/total;c.setFillColor(HexColor(colors[i%len(colors)]));c.wedge(cx-20,cy-20,cx+20,cy+20,angle,delta,fill=1,stroke=0);angle+=delta
            c.setFillColor(HexColor('#f1f5f8'));c.circle(cx,cy,11,fill=1,stroke=0)
        inset=60 if donut and any(v is not None for v in metrics.values()) else 10
        top=y+h-30;step=min(15,(h-37)/max(1,len(labels)))
        for i,label in enumerate(labels):
            value=metrics.get(label);value='Нет данных' if value is None else fmt(value)+((' '+suffix) if suffix else '')
            text(str(label),x+inset,top-i*step,w-inset-62,7)
            text(value,x+w-61,top-i*step,55,7,'#22766e')

    def map_panel(field):
        x,y,w,h=183,84,402,336
        c.setFillColor(HexColor('#f1f5f8'));c.roundRect(x,y,w,h,8,fill=1,stroke=0)
        c.saveState();p=c.beginPath();p.rect(x,y,w,h);c.clipPath(p,stroke=0)
        scale=.19
        from pyproj import Transformer
        transformer=Transformer.from_crs(4326,data['crs'],always_xy=True)
        def xy(lon,lat):
            a,b=transformer.transform(lon,lat);return x+w/2+(a-metric.x)*scale,y+h/2+(b-metric.y)*scale
        c.setStrokeColor(HexColor('#becbd4'));c.setLineWidth(1)
        for f in data.get('roads',[]):
            geom=shape(f['geometry']);lines=[geom] if geom.geom_type=='LineString' else list(geom.geoms) if geom.geom_type=='MultiLineString' else []
            for line in lines:
                p=c.beginPath()
                for i,(lon,lat) in enumerate(line.coords):
                    a,b=xy(lon,lat);p.moveTo(a,b) if i==0 else p.lineTo(a,b)
                c.drawPath(p)
        vals=[r.get(field) for r in cells if r.get(field) is not None];maximum=max(vals,default=1) or 1
        for row in cells:
            value=row.get(field)
            if value is None:continue
            geometry=shape(row['geometry'])
            polygons=[geometry] if geometry.geom_type=='Polygon' else list(geometry.geoms)
            for polygon in polygons:
                p=c.beginPath()
                for ring in [polygon.exterior,*polygon.interiors]:
                    for i,(lon,lat) in enumerate(ring.coords):
                        a,b=xy(lon,lat);p.moveTo(a,b) if i==0 else p.lineTo(a,b)
                    p.close()
                c.setFillColor(Color(.88,.37,.26,alpha=.15+.6*value/maximum));c.drawPath(p,fill=1,stroke=0)
            a,b=xy(geometry.centroid.x,geometry.centroid.y)
            compact=lambda value:'—' if value is None else fmt(value)
            label=(compact(row.get('residents'))+' / '+compact(row.get('workers'))) if field=='residents' else fmt(value)+' ₽'
            if x+50<a<x+w-50 and y+15<b<y+h-15:text(label,a-45,b+5,90,8)
        c.setFillColor(HexColor('#2563eb'));c.circle(x+w/2,y+h/2,6,fill=1,stroke=0)
        c.restoreState()
        if not vals:text('Операторская карта не подключена. Нет данных для цветового слоя.',x+15,y+h-20,w-30,11,'#576a7e')
        text('Схема · север сверху · синяя точка — локация',x+10,y+17,w-20,7)
        if vals:text('Мин '+fmt(min(vals))+' → Макс '+fmt(max(vals)),x+10,y+h-8,w-20,7)

    titles=['Демография: региональные оценки','Расходы: сценарий среднего чека'] if estimated else TITLES
    for i,title in enumerate(titles):
        if (start_page and canvas_has_content) or i:c.showPage()
        c.setFillColor(HexColor('#f1f5f8'));c.rect(0,0,162,540,fill=1,stroke=0)
        text('bestplaces',15,517,135,17,'#22766e',True)
        y=478
        nav=(['Оценка локации','Здание','Конкуренты и инфраструктура','Проходимость: сценарий','Население и зоны охвата','Карты населения и конкуренции','Демография и домохозяйства','Строительство','Аренда и продажа','Методика'] if estimated and start_page else BASE if start_page else [])+titles
        for item in nav:
            y-=text(item,15,y,135,6.4,'#22766e' if item==title else '#576a7e',item==title)+4
        text(title,183,510,747,22,'#22766e',True)
        source=str(operator.get('source'))+' · периоды исходников различаются' if operator.get('status')=='estimated' else (str(operator.get('source'))+' · '+str(operator.get('period_start'))+' — '+str(operator.get('period_end'))) if operator.get('status')=='available' else operator.get('reason','Операторские сведения отсутствуют для этой территории.')
        text(source,183,448,747,8,'#576a7e')
        if i==0:
            text('Стабильная аудитория: проживающие / работающие',183,432,402,10,'#22766e',True)
            map_panel('residents')
            card('Пол','gender',602,313,159,107,GROUPS['gender'],True)
            card('Возраст','age',771,313,159,107,GROUPS['age'])
            card('Структура предложения' if estimated else 'Топ-5 интересов','category_supply_shares' if estimated else 'interests',602,209,159,95,None if estimated else GROUPS['interests'])
            card('Инфраструктура' if estimated else 'Виды посетителей','visitor_types',771,209,159,95,None if estimated else GROUPS['visitor_types'],suffix='шт.' if estimated else 'чел.')
            card('Доход на человека, оценка' if estimated else 'Доходы','income',602,84,328,116,GROUPS['income'],True)
            text('ОЦЕНКА: пол и возраст — региональный профиль; доходы — логнормальная модель. Структура организаций не равна интересам людей. Работники: 20/офис + 5/точку торговли/питания, сценарий.' if estimated else 'Профиль посетителей относится только к центральной ячейке. Пропуски и скрытые оператором значения не заменяются нулями.',183,68,747,8)
        else:
            text('Средний чек: единый региональный сценарий' if estimated else 'Средний чек на территории, руб.',183,432,402,10,'#22766e',True)
            if estimated:
                metrics=data['estimates']
                c.setFillColor(HexColor('#f1f5f8'));c.roundRect(183,84,402,336,8,fill=1,stroke=0)
                text(fmt(metrics['average_check_rub'])+' ₽',203,382,362,30,'#22766e',True)
                text('Диапазон допущений: '+'–'.join(fmt(v) for v in metrics['average_check_range_rub'])+' ₽',203,325,362,13)
                text('Это одинаковый ориентир для всей территории. Данных о различиях среднего чека между домами нет, поэтому цветовая карта не строится.',203,275,362,12)
                text('Основа: региональные расходы / 90 условных покупок в месяц. Частота покупок 60–120 — допущение. Это не средний чек конкретной категории бизнеса и не кассовое измерение.',203,194,362,10)
            else:map_panel('average_check_rub')
            card('Структура категорий предложения, %' if estimated else 'Доля по количеству чеков','category_supply_shares' if estimated else 'receipt_shares',602,248,328,172)
            if estimated:
                metrics=data['estimates'];card('Сценарий расходов и покупок','scenario',602,84,328,154,labels=[])
                text('Расходы в месяц: '+str(round(metrics['monthly_expenditure_per_person_rub']))+' руб./чел.\nУсловных покупок в месяц: 90 (допущение)\nЧек: '+str(round(metrics['average_check_rub']))+' руб.\nДиапазон: '+'–'.join(str(round(v)) for v in metrics['average_check_range_rub'])+' руб.\nФискальная выручка не измеряется.',615,220,298,10)
            else:card('Доля по выручке','revenue_shares',602,84,328,154)
            text('Охват трат: '+str(operator.get('spending_scope') or 'Неизвестен; нельзя считать, что крупные сети и торговые центры учтены или исключены.'),183,68,747,8)
        c.setFont('BP',7);c.setFillColor(HexColor('#576a7e'));c.drawString(183,27,str(data['candidate'].get('address') or data['candidate']['name'])[:105]);c.drawRightString(935,27,str(start_page+i+1)+' · '+data['snapshot_date'][:10])
        c.drawString(183,15,'Источник агрегатов и полный паспорт: snapshot.json · © OpenStreetMap contributors')
