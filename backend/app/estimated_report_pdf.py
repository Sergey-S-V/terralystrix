"""Filled report from available observations and explicit scenarios, without placeholder pages."""
from pathlib import Path
from xml.sax.saxutils import escape
from shapely.geometry import Point,shape
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,PageBreak,Flowable
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.colors import HexColor

def render(data,path):
    from .location_reports import font_setup,fmt,source_label,BUSINESSES
    font_setup();estimate=data['estimates'];story=[]
    normal=ParagraphStyle('body',fontName='BP',fontSize=10,leading=15,spaceAfter=9)
    title=ParagraphStyle('title',parent=normal,fontName='BP-Bold',fontSize=23,leading=28,textColor=HexColor('#22766e'),spaceAfter=18,keepWithNext=True)
    small=ParagraphStyle('small',parent=normal,fontSize=8,leading=11,spaceAfter=0)
    def text(value,style=normal):story.append(Paragraph(escape(str(value)).replace('\n','<br/>'),style))
    def page(name):
        if story:
            # Let short sections share remaining space, especially after a split
            # table. Dedicated map pages keep their legends and both panels together.
            story.append(PageBreak() if name=='Тепловые карты населения и конкуренции' else Spacer(1,18))
        text(name,title)
    def table(headers,rows,widths=None):
        if not rows:text('По имеющемуся каталогу найдено 0 записей. Полнота реального мира неизвестна.');return
        cells=[[Paragraph(escape(str(v)).replace('\n','<br/>'),small) for v in row] for row in [headers,*rows]]
        class BalancedTable(Table):
            def split(self,width,height):
                # Keep useful groups at both sides of every continuation, not a
                # lone last record on an otherwise empty page.
                self._rowSplitRange=(4,-4) if len(self._cellvalues)>8 else None
                return super().split(width,height)
        t=BalancedTable(cells,colWidths=widths or [720/len(headers)]*len(headers),repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),HexColor('#dcefe9')),('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,-1),.4,HexColor('#d1dde3')),('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5)]));story.append(t);story.append(Spacer(1,12))
    def v(value):return 'Не опубликовано источником' if value is None else fmt(value)
    class ZoneMap(Flowable):
        def __init__(self,population=False):Flowable.__init__(self);self.width=720;self.height=150;self.population=population
        def draw(self):
            from .geoanalysis import projected
            from reportlab.lib.colors import Color
            c=self.canv;center=projected(Point(data['candidate']['lon'],data['candidate']['lat']),data['crs']);scale=.115
            from pyproj import Transformer
            transformer=Transformer.from_crs(4326,data['crs'],always_xy=True)
            def xy(lon,lat):
                a,b=transformer.transform(lon,lat);return 360+(a-center.x)*scale,75+(b-center.y)*scale
            c.saveState();clip=c.beginPath();clip.rect(0,0,720,150);c.clipPath(clip,stroke=0);c.setFillColor(HexColor('#f1f5f8'));c.rect(0,0,720,150,fill=1,stroke=0)
            c.setStrokeColor(HexColor('#b9cbd2'));c.setLineWidth(.7)
            for feature in data.get('roads',[]):
                line=shape(feature['geometry']);lines=[line] if line.geom_type=='LineString' else list(line.geoms) if line.geom_type=='MultiLineString' else []
                for road in lines:
                    p=c.beginPath()
                    for i,(lon,lat) in enumerate(road.coords):
                        a,b=xy(lon,lat);p.moveTo(a,b) if i==0 else p.lineTo(a,b)
                    c.drawPath(p)
            if self.population:
                features=(data.get('population_grid') or {}).get('features',[]);maximum=max((f['properties']['people'] for f in features),default=1) or 1
                for feature in features:
                    geometry=shape(feature['geometry']);polygons=[geometry] if geometry.geom_type=='Polygon' else list(geometry.geoms)
                    for polygon in polygons:
                        p=c.beginPath()
                        for i,(lon,lat) in enumerate(polygon.exterior.coords):
                            a,b=xy(lon,lat);p.moveTo(a,b) if i==0 else p.lineTo(a,b)
                        p.close();c.setFillColor(Color(.9,.4,.2,alpha=.1+.6*feature['properties']['people']/maximum));c.drawPath(p,fill=1,stroke=0)
            else:
                from collections import Counter
                grid=Counter()
                for r in data['objects']:
                    if r['distance_m']>500 or not (r.get('business')==data['business_category'] or data['business_category'] in r.get('categories',[])):continue
                    p=projected(Point(r['lon'],r['lat']),data['crs']);grid[(int(__import__('math').floor((p.x-center.x)/150)),int(__import__('math').floor((p.y-center.y)/150)))]+=1
                maximum=max(grid.values(),default=1)
                for (a,b),count in grid.items():
                    c.setFillColor(Color(.9,.4,.2,alpha=.15+.6*count/maximum));c.rect(360+a*150*scale,75+b*150*scale,150*scale,150*scale,fill=1,stroke=0)
            c.setStrokeColor(HexColor('#22766e'));c.circle(360,75,500*scale,stroke=1);c.setFillColor(HexColor('#2563eb'));c.circle(360,75,4,fill=1,stroke=0)
            c.setFont('BP',7);c.setFillColor(HexColor('#243748'));c.drawString(10,138,'Население: жители на ячейку 500 м · модель GHSL' if self.population else 'Конкуренты: число записей на ячейку 150 м · радиус 500 м');c.drawString(10,10,'Север сверху · синяя точка — локация · тёмный цвет — большее значение');c.restoreState()
    if data['template']!='mobile':
        page('Оценка параметров локации для бизнеса')
        text(data['candidate'].get('address') or data['candidate']['name']);text('Вид бизнеса: '+data['business_name']);text('Дата подготовки: '+data['snapshot_date'][:10])
        text('Отчёт подготовлен автоматически из открытых источников. Статистика региона, модель населения и сценарные допущения не являются замерами потока, кассовыми данными или портретом абонентов.')
        table(['Показатель','Значение / метод'],[['Население выбранной зоны, модель',fmt(estimate['population_people'])+' человек'],['Домохозяйства, сценарий',fmt(estimate['households'])+'; диапазон '+ '–'.join(fmt(x) for x in estimate['households_range'])],['Пеший поток через точку, сценарий',fmt(estimate['walking_people_hour'])+' чел./час; '+ '–'.join(fmt(x) for x in estimate['walking_people_hour_range'])],['Средний доход на человека, региональная основа',fmt(estimate['mean_income_rub'])+' руб./месяц'],['Средний чек, сценарий',fmt(estimate['average_check_rub'])+' руб.; '+ '–'.join(fmt(x) for x in estimate['average_check_range_rub'])]])
        page('Общая информация и здание')
        point=data['candidate'];text('Локация: '+point['name']);text('Координаты: '+str(point['lon'])+', '+str(point['lat']))
        buildings=[r for r in data.get('buildings',[]) if shape(r['geometry']).covers(Point(point['lon'],point['lat']))]
        if len(buildings)==1:
            building=buildings[0];tags=building['tags'];labels={'building':'Тип здания','building:levels':'Этажей','building:flats':'Квартир','building:material':'Материал','start_date':'Год постройки','addr:street':'Улица','addr:housenumber':'Номер дома'};table(['Параметр из OSM','Значение'],[[labels[k],val] for k,val in tags.items() if k in labels]);text('Источник: '+building['source_url'])
        else:text('Идентификация здания по открытой геометрии не подтверждена. Отчёт относится к выбранной точке; кадастровые и конструктивные характеристики не подставляются из соседних домов.')
        page('Преимущества, конкуренты и инфраструктура')
        near=[r for r in data['objects'] if r['distance_m']<=500];competitors=[r for r in near if r.get('business')==data['business_category'] or data['business_category'] in r.get('categories',[])]
        text('Найдено конкурентов в радиусе 500 м: '+str(len(competitors))+'. Число отражает доступный каталог; неподтверждённые дубли могут оставаться.')
        counts=__import__('collections').Counter(k for r in near for k in r.get('categories',[]));table(['Категория','Записей в каталоге'],[(BUSINESSES.get(k,{'transport':'Транспорт'}.get(k,k)),v) for k,v in sorted(counts.items())])
        table(['Конкурент','По прямой, м','Источники'],[[r.get('name','Организация'),fmt(r['distance_m']),source_label(r)] for r in competitors],[350,120,250])
        page('Проходимость: расчётный сценарий')
        text('Сценарий среднего пешего потока: население зоны × 2 выхода в день × доля прохождения через точку 5% / 24 часа. Диапазон доли прохождения 1–15%. Эти коэффициенты — допущения, а не найденные измерения.')
        table(['Показатель','Сценарий'],[['Средний пеший поток, чел./час',fmt(estimate['walking_people_hour'])],['Диапазон чувствительности','–'.join(fmt(x) for x in estimate['walking_people_hour_range'])],['Расчёт сотрудников в окружении',fmt(estimate['workers'])+'; сценарий '+ '–'.join(fmt(x) for x in estimate['workers_range'])]])
        text('Номинальная занятость: 20 работников на найденный офис и 5 на объект торговли/питания. Сценарий не учитывает фактическую площадь, штат или текущие перемещения. Автомобильный поток из этих входов не выводится.')
        page('Население и зоны охвата')
        rows=[]
        for label,row in [('Выбранная зона',data['calculation']),*[(minutes+' минут пешком',walk) for minutes,walk in data.get('walking_zones',{}).items()]]:
            pop=row.get('population') or {}
            if pop.get('people') is not None:rows.append([label,fmt(pop['people']),fmt(pop['people']/estimate['assumptions']['household_size']),pop.get('year'),fmt(pop['valid_coverage_fraction']*100)+' %' if pop.get('valid_coverage_fraction') is not None else 'Нет данных'])
        table(['Зона','Жители, модель','Домохозяйства, сценарий','Год модели','Охват'],rows)
        text('Размер домохозяйства '+fmt(estimate['assumptions']['household_size'])+' человека — сценарное допущение; чувствительность '+ '–'.join(fmt(v) for v in estimate['assumptions']['household_size_range'])+'. Изохроны рассчитаны по дорожному графу. Год GHSL сохраняется и не заменяется датой скачивания.')
        household_source=estimate.get('household_basis',{})
        if household_source.get('source_url'):text('Основа размера домохозяйства: '+household_source['territory_name']+', перепись на '+household_source['period']+'. Источник: '+household_source['source_url']+'. Перенос среднего на локацию — допущение, не подсчёт фактических семей.')
        page('Тепловые карты населения и конкуренции')
        story.append(ZoneMap(population=True));story.append(Spacer(1,20));story.append(ZoneMap())
        page('Демографический контекст и средние доходы')
        text('Региональная основа: '+estimate['baseline']['scope']+'; '+str(estimate['baseline']['year'])+'. Перенос профиля на точку — оценочная гипотеза.')
        table(['Пол, региональная основа','Доля, %'],[[k,fmt(val)] for k,val in estimate['regional_gender'].items()]);table(['Возраст, оценка по региону','Доля, %'],[[k,fmt(val)] for k,val in estimate['regional_age'].items()])
        text('Возраст 15–19 разделён равномерно для границы 18 лет. Остальные интервалы агрегированы из официальных пятилетних групп. Источник: '+estimate['baseline']['source_url'])
        text('Бюджет домохозяйства, сценарий: '+fmt(estimate['mean_household_income_rub'])+' руб./месяц. Основа дохода: '+str(estimate['income_source']['period'])+'; '+estimate['income_source']['source_url'])
        profiles=[p for context in data.get('context',[]) for p in context.get('household_profiles',[])]
        if profiles:
            text('Справочно: домохозяйства исходной территории по переписи. Эти итоги не относятся к окружению точки и не распределены по ячейкам карты.')
            rows=[]
            for profile in profiles:
                values={r['key']:r['value'] for r in profile['rows']}
                rows.append([profile['territory_name'],profile['period'],fmt(values.get('households_total')),fmt(values.get('households_single')),fmt(values.get('households_mean_size'))])
            table(['Территория переписи','Дата данных','Всего домохозяйств','Из одного человека','Средний размер'],rows,[235,95,145,140,105])
        page('Строительство и социальная инфраструктура')
        states={'osm_construction_observed':'Строительство замечено в OSM','planned_secondary_source':'План из вторичного источника','planned':'Запланировано','under_construction':'Строится','commissioned':'Введено','cancelled':'Отменено'}
        rows=data.get('construction',[]);table(['Новостройка','Статус','Источник'],[[r.get('name','Новостройка'),states.get(r.get('status'),r.get('status') or 'Публичный каталог'),r.get('source','Публичный каталог')] for r in rows])
        social=[r for r in data['objects'] if r['distance_m']<=300 and set(r.get('categories',[]))&{'health','education','transport'}];table(['Социальный объект','По прямой, м'],[[r.get('name','Объект'),fmt(r['distance_m'])] for r in social],[580,140])
        page('Аренда и продажа: доступные предложения')
        text('Автоматически проверены публичные сборщики текущих объявлений. Радиус статистики — 1 км. Число предложений: '+str(len(data['offers']))+'. Пустая локальная выборка не заменяется фиктивными ценами.')
        for deal,label in [('rent','Аренда, руб./м²/месяц'),('sale','Продажа, руб./м²')]:
            text(label);matrix=data['price_matrices'][deal]
            if not matrix and (data.get('city_market_context') or {}).get('price_matrices',{}).get(deal):
                matrix=data['city_market_context']['price_matrices'][deal];text('ОЦЕНКА ДЛЯ ЛОКАЦИИ: городской ценовой ориентир, не локальная выборка. '+data['city_market_context']['note'])
            types={'retail':'Торговое','office':'Офис','warehouse':'Склад','industrial':'Производство','other':'Свободное назначение'}
            table(['Тип','Этаж','Площадь, м²','Объявлений','Мин','Медиана','Макс'],[[types.get(r['type'],r['type']),r['floor'],r['area'],r['count'],fmt(r['min']),fmt(r['median']),fmt(r['max'])] for r in matrix])
        for r in data['offers']:
            text((r.get('address') or r.get('name') or 'Предложение')+' · '+{'rent':'Аренда','sale':'Продажа'}.get(r['deal_type'],r['deal_type'])+' · '+fmt(r['area_m2'])+' м²')
            url=r.get('source_url')
            if url:
                from .location_reports import safe_url
                url=safe_url(url)
                if url:story.append(Paragraph('<link href="'+escape(url,{'"':'&quot;'})+'">Открыть объявление</link>',normal))
        page('Методика, источники и границы оценки')
        for line in estimate['limitations']:text(line)
        text('Не оцениваются без прямого источника: гражданство и миграционный статус посетителей, кадастровый номер и конструктив здания, фактические ККТ/чеки/безналичные платежи, реновация, измеренный автомобильный поток. Пустые страницы этих показателей не включены.')
        text('Все параметры, источники, диапазоны, попытки автосбора и год данных сохранены в snapshot.json. Диапазоны чувствительности не являются доверительными интервалами. Инвестиционная рекомендация и проверенный прогноз выручки не сформированы.')
    document=SimpleDocTemplate(str(path),pagesize=(960,540),leftMargin=120,rightMargin=120,topMargin=45,bottomMargin=48,title='Оценка локации · открытые источники и сценарии',author='Bestplaces')
    def footer(c,doc):
        c.setFont('BP',7);c.setFillColor(HexColor('#576a7e'));c.drawString(120,25,'РАСЧЁТНАЯ ОЦЕНКА · '+data['snapshot_date'][:10]+' · © OpenStreetMap contributors');c.drawRightString(840,25,str(doc.page))
    if data['template']=='mobile':
        # Mobile-only does not need a blank cover page.
        from reportlab.pdfgen import canvas
        from .mobile_report import render_pages
        c=canvas.Canvas(str(path),pagesize=(960,540));render_pages(c,data);c.save()
    else:
        document.build(story,onFirstPage=footer,onLaterPages=footer)
        if data['template']=='combined':
            from .mobile_report import render_pages
            from reportlab.pdfgen import canvas
            from pypdf import PdfReader,PdfWriter
            import io
            body=io.BytesIO();c=canvas.Canvas(body,pagesize=(960,540));render_pages(c,data,start_page=len(PdfReader(path).pages),canvas_has_content=False);c.save()
            writer=PdfWriter();writer.append(str(path));writer.append(io.BytesIO(body.getvalue()));pending=Path(str(path)+'.pending');writer.write(str(pending));pending.replace(path)
