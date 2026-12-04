export function zoneProperties(row:any,analysis:any){
 const route=row.routing??{},pop=row.population??{}
 return {analysis_id:analysis.id,candidate_id:row.candidate.id,name:row.candidate.name,zone_kind:row.zone_kind,mode:route.mode,minutes:route.minutes,radius_m:row.radius_m,walking_speed_kmh:route.walking_speed_kmh,graph_boundary_partial:route.graph_boundary_partial===true,graph_id:route.graph_id,created_at:analysis.created_at,stale:analysis.stale===true,count:row.count??null,people:pop.people??null,population_year:pop.year??null,coverage:pop.valid_coverage_fraction??null}
}
export function zoneInfo(p:any){
 const walking=p.zone_kind==='isochrone'&&p.mode==='pedestrian',driving=p.zone_kind==='isochrone'&&p.mode==='auto'
 const title=walking?`Пешая доступность${p.minutes!=null?' · '+p.minutes+' мин':''}`:driving?`Доступность на автомобиле${p.minutes!=null?' · '+p.minutes+' мин':''}`:p.zone_kind==='radius'?`Окружение по радиусу${p.radius_m!=null?' · '+p.radius_m+' м':''}`:'Заданная зона расчёта'
 const explanation=walking?'Контур показывает область, до которой можно дойти от локации за указанное время. Форма зависит от дорожек, переходов, доступных проходов и ограничений дорожного графа.':driving?'Контур показывает область поездки за указанное время по дорожной сети. Используются модельные скорости без текущих пробок.':p.zone_kind==='radius'?'Окружение по прямой от локации. Время в пути и дорожные препятствия в этот контур не входят.':'Область, выбранная для расчёта населённости и объектов каталога.'
 const number=(v:any)=>Number(v).toLocaleString('ru-RU',{maximumFractionDigits:1})
 const lines=[explanation,'Внутри контура считаются население и объекты по условиям сохранённого расчёта. Цвет обозначает границу зоны, а не уровень пешеходного потока.']
 if(walking&&p.walking_speed_kmh!=null)lines.push(`Скорость ходьбы в модели: ${number(p.walking_speed_kmh)} км/ч.`)
 lines.push(p.people==null?'Население: нет данных.':`Население по модели: ${number(p.people)} человек${p.population_year!=null?' · '+p.population_year+' год':''}.`)
 lines.push(p.count==null?'Объекты каталога: нет данных.':`Объектов по условиям расчёта: ${number(p.count)}.`)
 if(p.coverage!=null)lines.push(`Покрытие растра населения: ${number(Number(p.coverage)*100)}%.`)
 if(p.stale===true||p.stale==='true')lines.push('Расчёт устарел: изменились исходные данные или параметры. Для актуального результата рассчитайте окружение заново.')
 if(p.graph_boundary_partial===true||p.graph_boundary_partial==='true')lines.push('Контур близок к границе дорожного графа: доступность может быть усечена. Отсутствующая часть не означает невозможность пройти.')
 return {title,explanation,lines}
}
