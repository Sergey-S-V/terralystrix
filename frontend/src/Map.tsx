import {categoryRoot,specificCategoryLabels,categoryColors} from './categories'
import {placeTitle} from './placeLabels'
import {useEffect,useRef,useState} from 'react'
import * as maplibregl from 'maplibre-gl'
import {type GeoJSONSource, type Map as GLMap} from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import type {FeatureCollection} from 'geojson'
import {categories,type Project,type Candidate} from './api'
import {localBasemap} from './localBasemap'
import {heatColor} from './mapScales'
import {zoneInfo} from './zoneInfo'
import ZoneGuide from './ZoneGuide'
type Props={project:Project;candidates:Candidate[];places:FeatureCollection;zones:FeatureCollection;selected?:string;layers:Record<string,boolean>;online:boolean;basemap?:any;opacity:number;mode:string;draw:number[][];mvpData?:any;businessData?:any;onBusinessCell?:(id:string)=>void;navigation?:[number,number];filterCenter?:{lon:number;lat:number};onPoint:(lon:number,lat:number)=>void;onCancelDraw:()=>void;onBounds:(bbox:string,view:object)=>void;onCandidate:(id:string)=>void;onPlace:(id:string)=>void;onOffer:(offer:any)=>void;onOverlay:(value:any)=>void;onZoneResult?:(analysisId:string)=>void;onHideZones?:()=>void;onHideZoneGuide?:()=>void}
const EMPTY:FeatureCollection={type:'FeatureCollection',features:[]}
const businessNames=categories
const propertyNames:Record<string,string>={retail:'Торговое помещение',office:'Офис',warehouse:'Склад',industrial:'Производственное помещение',other:'Помещение'}
const brandNames:Record<string,string>={ozon:'Ozon',wildberries:'Wildberries',yandex:'Яндекс'}
function objectName(value:any){return /^Строительство OSM (way|node|relation)\//.test(value??'')?'Объект строительства':value||'Объект без названия'}
function pointLabel(feature:any){const p=feature.properties??{},c=feature.geometry.coordinates;return `${objectName(p.name)} · ${p.address||`${Number(c[1]).toFixed(5)}, ${Number(c[0]).toFixed(5)}`}`}
function popupCard(title:string){
 const root=document.createElement('section');root.className='map-object-card';root.setAttribute('aria-label','Карточка объекта на карте')
 const heading=document.createElement('h3');heading.textContent=title;root.append(heading)
 return root
}
function popupLine(root:HTMLElement,text:unknown){if(text==null||text==='')return;const line=document.createElement('p');line.textContent=String(text);root.append(line)}
function popupButton(root:HTMLElement,text:string,action:()=>void){const button=document.createElement('button');button.type='button';button.textContent=text;button.onclick=action;root.append(button);return button}
function popupLink(root:HTMLElement,url:unknown,label='Открыть источник'){
 if(typeof url!=='string')return
 try{const parsed=new URL(url);if(!['https:','http:'].includes(parsed.protocol)||parsed.username||parsed.password)return
 const link=document.createElement('a');link.href=parsed.href;link.target='_blank';link.rel='noopener noreferrer';link.textContent=label;root.append(link)
 }catch{/* A missing or malformed source URL does not prevent opening the card. */}
}
function observedDate(value:unknown){const date=new Date(String(value));return Number.isNaN(date.getTime())?'':date.toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})+' МСК'}
function money(value:unknown){return value!=null&&Number.isFinite(Number(value))?Math.round(Number(value)).toLocaleString('ru-RU'):'Цена не указана'}
maplibregl.setWorkerUrl(workerUrl)
export default function MapView(props:Props){
 const zoneOpener=useRef<(id:string)=>void>(()=>{})
 const element=useRef<HTMLDivElement>(null),map=useRef<GLMap|null>(null),latest=useRef(props)
 const [ready,setReady]=useState(false),[error,setError]=useState('')
 latest.current=props
 useEffect(()=>{
  let instance:GLMap
  let activePopup:maplibregl.Popup|undefined
  try { instance=new maplibregl.Map({container:element.current!,center:[37.6125,55.77],zoom:14,locale:{'NavigationControl.ZoomIn':'Увеличить','NavigationControl.ZoomOut':'Уменьшить','NavigationControl.ResetBearing':'Сбросить поворот'},style:{version:8,sources:{},layers:[{id:'background',type:'background',paint:{'background-color':'#eaf0ee'}}]},attributionControl:{compact:false,customAttribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>'}}) }
  catch {setError('Карта WebGL недоступна в этом браузере. Списки, ввод координат и расчёты остаются доступны.');return}
  map.current=instance;instance.addControl(new maplibregl.NavigationControl(),'top-right')
  instance.getCanvas().setAttribute('aria-label','Карта проекта '+props.project.name)
  instance.on('load',()=>{
   for(const [id,data] of [['territory',{type:'FeatureCollection',features:[{type:'Feature',geometry:props.project.territory,properties:{}}]}],['zones',EMPTY],['candidates',EMPTY],['draw',EMPTY],['mvp-population',EMPTY],['mvp-potential',EMPTY],['mvp-offers',EMPTY],['mvp-rent',EMPTY],['mvp-sale',EMPTY],['research-construction',EMPTY],['research-footfall',EMPTY],['research-search',EMPTY],['business-opportunities',EMPTY]] as const){instance.addSource(id,{type:'geojson',data:data as FeatureCollection})}
   instance.addSource('places',{type:'geojson',data:EMPTY,cluster:true,clusterRadius:32,clusterMaxZoom:16})
   instance.addSource('osm',{type:'raster',tiles:['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],tileSize:256,minzoom:0,maxzoom:19})
   instance.addLayer({id:'osm',type:'raster',source:'osm',layout:{visibility:props.online?'visible':'none'},paint:{'raster-opacity':.8}},'background')
   // Background goes under the raster while local overlays always remain available.
   instance.moveLayer('background','osm')
   instance.addLayer({id:'territory-line',type:'line',source:'territory',paint:{'line-color':'#306d70','line-width':2,'line-dasharray':[3,2]}})
   instance.addLayer({id:'zones-fill',type:'fill',source:'zones',paint:{'fill-color':'#29a6a0','fill-opacity':.17}})
   instance.addLayer({id:'zones-line',type:'line',source:'zones',paint:{'line-color':'#178c88','line-width':2}})
   instance.addLayer({id:'mvp-population-fill',type:'fill',source:'mvp-population',paint:{'fill-color':heatColor('population'),'fill-opacity':.62,'fill-outline-color':'#ffffff'}})
   instance.addLayer({id:'mvp-potential-fill',type:'fill',source:'mvp-potential',paint:{'fill-color':heatColor('potential'),'fill-opacity':.48,'fill-outline-color':'#ffffff'}})
   instance.addLayer({id:'mvp-rent-fill',type:'fill',source:'mvp-rent',paint:{'fill-color':heatColor('rent'),'fill-opacity':.68,'fill-outline-color':'#ffffff'}})
   instance.addLayer({id:'mvp-sale-fill',type:'fill',source:'mvp-sale',paint:{'fill-color':heatColor('sale'),'fill-opacity':.68,'fill-outline-color':'#ffffff'}})
   instance.addLayer({id:'business-opportunities-fill',type:'fill',source:'business-opportunities',paint:{'fill-color':['get','color'],'fill-opacity':.58,'fill-outline-color':'#ffffff'}})
   instance.addLayer({id:'business-opportunities-selected',type:'line',source:'business-opportunities',filter:['==',['get','selected'],true],paint:{'line-color':'#163b50','line-width':3}})
   instance.addLayer({id:'mvp-offer-points',type:'circle',source:'mvp-offers',paint:{'circle-color':['match',['get','deal_type'],'rent','#dc8740','#bd6594'],'circle-radius':7,'circle-stroke-color':'white','circle-stroke-width':2}})
   instance.addLayer({id:'research-search-fill',type:'fill',source:'research-search',paint:{'fill-color':'#288fd1','fill-opacity':.25,'fill-outline-color':'#00649e'}})
   instance.addLayer({id:'research-construction-points',type:'circle',source:'research-construction',paint:{'circle-color':'#ba642c','circle-radius':9,'circle-stroke-color':'white','circle-stroke-width':2}})
   instance.addLayer({id:'research-footfall-points',type:'circle',source:'research-footfall',paint:{'circle-color':['interpolate',['linear'],['get','rate_per_minute'],0,'#b9dbec',5,'#5488c4',20,'#532e9c'],'circle-radius':13,'circle-stroke-color':'white','circle-stroke-width':2}})
   instance.addLayer({id:'places-clusters',type:'circle',source:'places',filter:['has','point_count'],paint:{'circle-color':'#81b6a6','circle-radius':['step',['get','point_count'],12,20,17,100,23],'circle-stroke-color':'#fff','circle-stroke-width':2}})
    instance.addLayer({id:'places-cluster-count',type:'symbol',source:'places',filter:['has','point_count'],layout:{'text-field':['to-string',['get','point_count']],'text-size':12,'text-allow-overlap':true},paint:{'text-color':'#173f3b'}})
   instance.addLayer({id:'places-points',type:'circle',source:'places',filter:['!',['has','point_count']],paint:{'circle-color':['coalesce',['get','category_color'],'#4f9983'],'circle-radius':5,'circle-stroke-color':'white','circle-stroke-width':1}})
   instance.addLayer({id:'candidates-points',type:'circle',source:'candidates',paint:{'circle-color':['case',['==',['get','kind'],'own'],'#4772ba','#164e60'],'circle-radius':10,'circle-stroke-color':'white','circle-stroke-width':3}})
   instance.addLayer({id:'draw-points',type:'circle',source:'draw',filter:['==',['geometry-type'],'Point'],paint:{'circle-color':'#ca7354','circle-radius':5}})
   instance.addLayer({id:'draw-line',type:'line',source:'draw',filter:['==',['geometry-type'],'LineString'],paint:{'line-color':'#ca7354','line-width':2}})
   const raw=props.project.territory as any
   const coordinates=raw.coordinates.flat(raw.type==='MultiPolygon'?2:1) as number[][]
   if(coordinates.length){const bounds=new maplibregl.LngLatBounds();coordinates.forEach(c=>bounds.extend(c as [number,number]));instance.fitBounds(bounds,{padding:45,maxZoom:15,duration:0})}
   const stored=props.project.view as any
   if(stored.center&&stored.zoom){instance.jumpTo({center:stored.center,zoom:stored.zoom})}
   const update=()=>{const b=instance.getBounds();const center=instance.getCenter();latest.current.onBounds([b.getWest(),b.getSouth(),b.getEast(),b.getNorth()].join(','),{center:[center.lng,center.lat],zoom:instance.getZoom()})}
   instance.on('moveend',update);update();setReady(true)
  })
  const showPopup=(center:maplibregl.LngLatLike,card:HTMLElement)=>{
   activePopup?.remove();activePopup=new maplibregl.Popup({maxWidth:'320px',closeButton:true,offset:12}).setLngLat(center).setDOMContent(card).addTo(instance)
   activePopup.getElement().querySelector('button.maplibregl-popup-close-button')?.setAttribute('aria-label','Закрыть карточку объекта')
   return activePopup
  }
  const openObject=(feature:any,layer:string)=>{
   const p=feature.properties??{},center=feature.geometry.coordinates as [number,number]
   let card:HTMLElement
   if(layer.startsWith('research-')){
    card=popupCard(objectName(p.name??(layer==='research-footfall-points'?'Замер проходимости':'Строительство')))
    if(layer==='research-footfall-points'){
     popupLine(card,`${p.count} человек за ${p.minutes} мин · ${(Number(p.rate_per_minute)*60).toFixed(1)} чел./час за период замера`)
     popupLine(card,`${observedDate(p.start)} — ${observedDate(p.end)}`);popupLine(card,p.method)
     popupLine(card,'Замер в указанное время; не средний поток за весь день.')
    }else{
     popupLine(card,p.address);popupLine(card,({osm_construction_observed:'OSM: объект отмечен как строящийся',occupancy_started:'Застройщик сообщил о начале заселения'} as Record<string,string>)[p.status]??p.status)
     popupLine(card,p.commissioning_date?`Ввод: ${p.commissioning_date}`:'Дата ввода не подтверждена')
     popupLine(card,p.occupancy_date?`Начало заселения: ${p.occupancy_date}`:'')
     popupLine(card,p.planned_flats!=null?`Квартир по источнику: ${p.planned_flats}`:'Количество квартир неизвестно')
     popupLine(card,'Будущие квартиры не включаются в фактическое население.');popupLine(card,'Точка из публичного источника; расположение входа не подтверждено.')
    }
    popupLine(card,`Источник: ${p.source==='OpenStreetMap construction tags'?'OpenStreetMap · отметки строительства':p.source??'не указан'}`);popupLink(card,p.source_url)
   }else if(layer==='candidates-points'){
    const candidate=latest.current.candidates.find(c=>c.id===String(p.id));if(!candidate)return
    latest.current.onCandidate(candidate.id);card=popupCard(candidate.name)
    popupLine(card,candidate.kind==='own'?'Своя локация':'Кандидат на размещение');popupLine(card,candidate.address)
    const premises=candidate.premises as any
    if(premises?.area_m2!=null)popupLine(card,`${premises.area_m2} м²`)
    if(premises?.rent_rub!=null)popupLine(card,`Аренда: ${money(premises.rent_rub)} ₽${premises.rent_unit==='per_m2'?'/м²':''}${premises.rent_period==='year'?'/год':premises.rent_period==='month'?'/мес':' · период не указан'}`)
    popupLine(card,candidate.notes);popupLine(card,`Координаты: ${candidate.coordinate_source}`)
    popupLink(card,premises?.source_url);popupLine(card,'Локация выбрана для расчёта окружения в правой панели.')
   }else if(layer==='mvp-offer-points'){
    const offer=latest.current.mvpData?.offers?.offers?.find((o:any)=>String(o.offer_key)===String(p.offer_key)&&o.source===p.source)??p
    latest.current.onOffer(offer);card=popupCard(offer.name??'Помещение');popupLine(card,offer.address)
    popupLine(card,`${offer.deal_type==='rent'?'Аренда':'Продажа'} · ${propertyNames[offer.property_type]??'Помещение'} · ${offer.area_m2} м²`)
    popupLine(card,offer.deal_type==='rent'?(offer.monthly_total_rub==null?`${money(offer.price_rub)} ₽${offer.price_unit==='per_m2'?'/м²':''} в объявлении · период аренды не указан`:`${money(offer.monthly_total_rub)} ₽/мес · ${money(offer.price_m2_month)} ₽/м²/мес`):`${money(offer.sale_total_rub)} ₽ · ${money(offer.price_m2)} ₽/м²`)
    popupLine(card,`Источник: ${offer.source}`);popupLine(card,offer.observed_at?`Собрано: ${observedDate(offer.observed_at)}`:'Дата наблюдения неизвестна')
    popupLine(card,'Цена предложения; доступность и вход нужно подтвердить.');popupLink(card,offer.source_url)
    popupLine(card,'Добавление в кандидаты — в панели сценария.')
   }else{
    const place=latest.current.places.features.find(f=>String(f.properties?.id)===String(p.id))?.properties??p
    latest.current.onPlace(String(place.id));card=popupCard(place.name||'Объект без названия');popupLine(card,place.address||'Адрес не указан в источнике')
    const groups=Array.isArray(place.categories)?place.categories:[]
    popupLine(card,[specificCategoryLabels(groups).join(', ')||businessNames[place.business_category],brandNames[place.brand]??place.brand].filter(Boolean).join(' · '))
    popupLine(card,`Точка: ${Number(center[1]).toFixed(6)}, ${Number(center[0]).toFixed(6)}`)
    popupLine(card,`Источник: ${place.source_id??'не указан'}`);popupLine(card,place.observed_at?`Наблюдение: ${observedDate(place.observed_at)}`:'Дата наблюдения неизвестна')
    popupLine(card,place.phone?`Телефон: ${place.phone}`:'');popupLine(card,place.opening_hours?`Часы работы: ${place.opening_hours}`:'');popupLine(card,place.description?String(place.description).slice(0,400):'')
    const sources=Array.isArray(place.sources)?place.sources:[]
    if(sources.length){for(const source of sources)popupLink(card,source.source_url,source.source_id==='osm'?'OpenStreetMap':source.source_id==='yandex_browser'?'Яндекс Карты':source.source_id)}else popupLink(card,place.source_url)
    if(Array.isArray(place.merged_members)&&place.merged_members.length)popupLine(card,`Объединено ${place.merged_members.length+1} записей; источники полей и отмена доступны справа.`)
    popupLink(card,place.website,'Сайт организации');popupLine(card,'Наблюдения и ручные отметки — в карточке каталога справа.')
   }
   showPopup(center,card)
  }
  const pointLayers=['candidates-points','places-points','mvp-offer-points','places-clusters','research-construction-points','research-footfall-points']
  const fillLayers=['business-opportunities-fill','mvp-population-fill','mvp-potential-fill','mvp-rent-fill','mvp-sale-fill','research-search-fill','zones-fill']
  const openZone=(hit:any,center:maplibregl.LngLatLike)=>{
   const p=hit.properties??{},info=zoneInfo(p),card=popupCard(info.title)
   popupLine(card,`Локация: ${p.name??'не указана'}`)
   for(const line of info.lines)popupLine(card,line)
   if(p.created_at)popupLine(card,`Расчёт: ${observedDate(p.created_at)}`)
   const original=latest.current.zones.features.find(f=>f.properties?.candidate_id===p.candidate_id)
   if(original)popupButton(card,'Показать весь контур',()=>{
    const bounds=new maplibregl.LngLatBounds()
    const extend=(v:any)=>{if(Array.isArray(v)&&typeof v[0]==='number'){bounds.extend(v as [number,number]);return}if(Array.isArray(v))v.forEach(extend)}
    extend((original.geometry as any).coordinates);if(!bounds.isEmpty())instance.fitBounds(bounds,{padding:70,maxZoom:16,duration:300})
   })
   if(p.candidate_id)popupButton(card,'Выбрать эту локацию',()=>latest.current.onCandidate(String(p.candidate_id)))
   if(latest.current.onZoneResult)popupButton(card,'Открыть результат расчёта',()=>latest.current.onZoneResult?.(String(p.analysis_id)))
   if(latest.current.onHideZones)popupButton(card,'Скрыть зоны',()=>{activePopup?.remove();latest.current.onHideZones?.()})
   showPopup(center,card)
  }
  zoneOpener.current=id=>{const f=latest.current.zones.features.find(f=>String(f.properties?.candidate_id)===id);if(!f)return;const c=latest.current.candidates.find(c=>c.id===id);openZone({properties:f.properties},c?[c.lon,c.lat]:instance.getCenter())}
  instance.on('mousemove',event=>{
   if(!instance.getLayer('places-points'))return
   instance.getCanvas().style.cursor=latest.current.mode==='navigate'?(instance.queryRenderedFeatures(event.point,{layers:[...pointLayers,...fillLayers]}).length?'pointer':''):'crosshair'
  })
  instance.on('click',async event=>{
   if(latest.current.mode!=='navigate'){activePopup?.remove();latest.current.onPoint(event.lngLat.lng,event.lngLat.lat);return}
   if(!instance.getLayer('places-points'))return
   // Small targets are selectable with a six-pixel margin; polygons never cover point clicks.
   const hits=instance.queryRenderedFeatures([[event.point.x-6,event.point.y-6],[event.point.x+6,event.point.y+6]],{layers:pointLayers})
   const seen=new Set<string>();const points=hits.filter(hit=>{
    const p=hit.properties,id=`${hit.layer.id}:${p.id??p.cluster_id??p.key??p.observation_id??`${p.source}:${p.offer_key}`}`
    if(seen.has(id))return false;seen.add(id);return true
   })
   if(points.length>1){
    const card=popupCard(`Объекты рядом: ${points.length}`)
    for(const hit of points)popupButton(card,hit.layer.id==='places-clusters'?`Группа: ${hit.properties.point_count} объектов`:hit.layer.id==='candidates-points'?`Локация: ${latest.current.candidates.find(c=>c.id===String(hit.properties.id))?.name??'Без названия'}`:hit.layer.id==='mvp-offer-points'?`${hit.properties.deal_type==='rent'?'Аренда':'Продажа'}: ${pointLabel(hit)}`:pointLabel(hit),()=>{if(hit.layer.id==='places-clusters')void openCluster(hit);else openObject(hit,hit.layer.id)})
    showPopup(event.lngLat,card);return
   }
   const areas=points.length?[]:instance.queryRenderedFeatures(event.point,{layers:fillLayers})
   const zones=areas.filter(h=>h.layer.id==='zones-fill')
   if(!points.length&&areas[0]?.layer.id==='zones-fill'&&zones.length>1){
    const card=popupCard('Пересечение зон доступности'),seen=new Set<string>()
    for(const hit of zones){const id=String(hit.properties.candidate_id);if(seen.has(id))continue;seen.add(id);popupButton(card,`${hit.properties.name??'Локация'} · ${zoneInfo(hit.properties).title}`,()=>openZone(hit,event.lngLat))}
    showPopup(event.lngLat,card);return
   }
   const hit=points[0]??areas[0]
   if(!hit){activePopup?.remove();return}
   if(hit.layer.id==='places-clusters'){await openCluster(hit);return}
   if(pointLayers.includes(hit.layer.id)){openObject(hit,hit.layer.id);return}
   if(hit.layer.id==='zones-fill'){openZone(hit,event.lngLat);return}
   if(hit.layer.id==='research-search-fill'){
    const p=hit.properties,card=popupCard('Предварительный отбор территории')
    popupLine(card,`Население ячейки: ${money(p.people_model)} чел. · модель ${p.population_year}`)
    popupLine(card,`Конкуренты: ${p.competitors} · показатель ${Number(p.screening_score).toFixed(1)}`)
    popupLine(card,'Население ячейки / (1 + конкуренты в радиусе). Это не готовое помещение и не прогноз спроса.')
    showPopup(event.lngLat,card);return
   }
   if(hit.layer.id==='business-opportunities-fill'){
    latest.current.onBusinessCell?.(String(hit.properties.cell_id))
    const b=latest.current.businessData,r=b?.result?.cells?.find((c:any)=>c.id===String(hit.properties.cell_id))?.categories[hit.properties.category||b.category]
    if(r){const card=popupCard(r.label+(r.quality==='unsupported_model'?' · окружение':' · экономика зоны'));if(r.quality==='unsupported_model'){popupLine(card,'Финансовая модель ещё не подготовлена; прибыль и рейтинг не рассчитываются.');popupLine(card,`Объектов категории в ${r.context_radius_m} м: ${r.competitors}; полнота рынка неизвестна.`)}else{popupLine(card,`Индекс модели: ${r.score??'—'}/100; не вероятность успеха`);popupLine(card,`Базовый сценарий: ${money(r.scenarios.base.profit_rub)} ₽/мес после расходов`)}popupLine(card,'Данные, ограничения и подробности выбранной зоны — в панели справа.');showPopup(event.lngLat,card)}
    return
   }
   latest.current.onOverlay({...hit.properties,layer:hit.layer.id})
   const p=hit.properties,card=popupCard(hit.layer.id==='mvp-population-fill'?'Население':hit.layer.id==='mvp-potential-fill'?'Потенциал по POI':hit.layer.id==='mvp-rent-fill'?'Цены аренды':'Цены продажи')
   popupLine(card,hit.layer.id==='mvp-population-fill'?`${money(p.density_people_km2_valid_area)} чел./км² · модель ${p.year} · ${p.source}`:hit.layer.id==='mvp-potential-fill'?`Индекс по POI: ${p.index}/100 · ${p.poi_count} объектов. Это не измеренный поток людей.`:`${p.median_rub_m2==null?'Недостаточно данных':money(p.median_rub_m2)} ${p.unit} · ${p.sample_count} объявлений · ${propertyNames[p.property_type]??p.property_type}. Цена предложения, не сделки.`)
   showPopup(event.lngLat,card)
  })
  const openCluster=async(feature:any)=>{
   const p=feature.properties,source=instance.getSource('places') as GeoJSONSource,center=feature.geometry.coordinates as [number,number]
   const card=popupCard(`Группа: ${p.point_count} объектов`),popup=showPopup(center,card)
   popupLine(card,'Выберите объект из списка или приблизьте карту.')
   const status=document.createElement('p');status.textContent='Загрузка объектов…';card.append(status)
   let offset=0
   const more=popupButton(card,'Ещё объекты',()=>void loadLeaves());more.hidden=true
   const loadLeaves=async()=>{
    more.disabled=true
    try{
     const leaves=await source.getClusterLeaves(Number(p.cluster_id),20,offset)
     if(activePopup!==popup||!popup.isOpen())return
     for(const leaf of leaves){const button=popupButton(card,pointLabel(leaf),()=>openObject(leaf,'places-points'));card.insertBefore(button,more)}
     offset+=leaves.length;status.textContent=`Показано ${offset} из ${p.point_count}`;more.hidden=offset>=Number(p.point_count)
    }catch{if(activePopup===popup)status.textContent='Состав группы изменился. Нажмите на группу повторно.'}finally{more.disabled=false}
   }
   popupButton(card,'Приблизить группу',async()=>{
    try{const zoom=await source.getClusterExpansionZoom(Number(p.cluster_id));if(activePopup!==popup||!popup.isOpen())return;popup.remove();instance.easeTo({center,zoom})}
    catch{status.textContent='Состав группы изменился. Нажмите на группу повторно.'}
   })
   await loadLeaves()
  }
  instance.on('error',(event)=>{if(String(event.error).includes('tile.openstreetmap'))setError('Подложка недоступна. Сохранённые объекты и зоны остаются на карте.');else if((event as any).sourceId==='local-basemap'||String(event.error).includes('pmtiles'))setError('Локальные тайлы недоступны. Проверьте файл и паспорт подложки.')})
  return ()=>{instance.remove();map.current=null;setReady(false)}
 },[props.project.id,props.project.revision])
 useEffect(()=>{
  const instance=map.current;if(!ready||!instance||!instance.getSource('places'))return
  const data={...props.places,features:props.places.features.filter(f=>(f.properties?.categories??[]).some((category:string)=>['transport','education','health'].includes(category))?props.layers.infrastructure:props.layers.poi).map(f=>({...f,properties:{...f.properties,group:categoryRoot((f.properties?.categories??[])[0]??'services'),category_color:categoryColors[(props.mvpData?.selectedCategories??[]).find((c:string)=>(f.properties?.categories??[]).includes(c))??categoryRoot((f.properties?.categories??[])[0]??'services')]??'#4f9983'}}))}
  ;(instance.getSource('places') as GeoJSONSource).setData(data)
  ;(instance.getSource('candidates') as GeoJSONSource).setData({type:'FeatureCollection',features:props.candidates.filter(c=>props.layers[c.kind==='own'?'own':'candidates']).map(c=>({type:'Feature',geometry:{type:'Point',coordinates:[c.lon,c.lat]},properties:{id:c.id,kind:c.kind}}))})
  ;(instance.getSource('zones') as GeoJSONSource).setData(props.zones)
  const business=props.businessData??{}
  instance.setPaintProperty('business-opportunities-fill','fill-opacity',business.opacity??.32)
  ;(instance.getSource('business-opportunities') as GeoJSONSource).setData(business.geojson??EMPTY)
  instance.setLayoutProperty('business-opportunities-fill','visibility',business.enabled?'visible':'none')
  instance.setLayoutProperty('business-opportunities-selected','visibility',business.enabled?'visible':'none')
  const mvp=props.mvpData??{}
  const research=mvp.research??{}
  for(const kind of ['construction','footfall','search']){
   const value=research[kind];(instance.getSource('research-'+kind) as GeoJSONSource).setData(value?.type==='FeatureCollection'?value:EMPTY)
   instance.setLayoutProperty('research-'+kind+(kind==='search'?'-fill':'-points'),'visibility',research.layers?.[kind]&&!(business.enabled&&kind==='search')?'visible':'none')
  }
  ;(instance.getSource('mvp-population') as GeoJSONSource).setData(mvp.population?.type==='FeatureCollection'?mvp.population:EMPTY)
  ;(instance.getSource('mvp-potential') as GeoJSONSource).setData(mvp.potential?.type==='FeatureCollection'?mvp.potential:EMPTY)
  const offerFeatures=(mvp.offers?.offers??[]).filter((o:any)=>o.lon!=null&&o.lat!=null).map((o:any)=>({type:'Feature',geometry:{type:'Point',coordinates:[o.lon,o.lat]},properties:o}))
  ;(instance.getSource('mvp-offers') as GeoJSONSource).setData({type:'FeatureCollection',features:offerFeatures})
  const priceFeatures=mvp.offers?.grid?.features??[]
  ;(instance.getSource('mvp-rent') as GeoJSONSource).setData({type:'FeatureCollection',features:priceFeatures.filter((f:any)=>f.properties?.deal_type==='rent')})
  ;(instance.getSource('mvp-sale') as GeoJSONSource).setData({type:'FeatureCollection',features:priceFeatures.filter((f:any)=>f.properties?.deal_type==='sale')})
  const drawn:FeatureCollection={type:'FeatureCollection',features:props.draw.map(c=>({type:'Feature',geometry:{type:'Point',coordinates:c},properties:{}}))}
  if(props.draw.length>1)drawn.features.push({type:'Feature',geometry:{type:'LineString',coordinates:props.draw},properties:{}})
  ;(instance.getSource('draw') as GeoJSONSource).setData(drawn)
  for(const id of ['places-points','places-clusters','places-cluster-count'])instance.setLayoutProperty(id,'visibility',(props.layers.poi||props.layers.infrastructure)&&(!business.enabled||business.showObjects)?'visible':'none')
  for(const id of ['zones-fill','zones-line'])instance.setLayoutProperty(id,'visibility',props.layers.zones&&!business.enabled?'visible':'none')
  const enabled=mvp.layers??{}
  for(const [id,on] of [['mvp-population-fill',enabled.population],['mvp-potential-fill',enabled.potential],['mvp-offer-points',enabled.offers],['mvp-rent-fill',enabled.rent],['mvp-sale-fill',enabled.sale]] as const)instance.setLayoutProperty(id,'visibility',on&&!(business.enabled&&id!=='mvp-offer-points')?'visible':'none')
  instance.setPaintProperty('zones-fill','fill-opacity',props.opacity*.25)
  instance.setLayoutProperty('osm','visibility',props.online?'visible':'none')
  localBasemap(instance,props.basemap,!props.online&&!!props.basemap)
 },[ready,props.places,props.candidates,props.zones,props.layers,props.online,props.basemap,props.opacity,props.draw,props.mvpData,props.businessData])
 useEffect(()=>{if(props.navigation&&ready)map.current?.easeTo({center:props.navigation,zoom:16,duration:500})},[props.navigation,ready])
 useEffect(()=>{if(!ready||!map.current||!props.filterCenter)return;const marker=new maplibregl.Marker({color:'#80512c'}).setLngLat([props.filterCenter.lon,props.filterCenter.lat]).setPopup(new maplibregl.Popup().setText('Центр фильтра расстояния')).addTo(map.current);return()=>{marker.remove()}},[ready,props.filterCenter?.lon,props.filterCenter?.lat])
 useEffect(()=>{const candidate=props.candidates.find(c=>c.id===props.selected);if(candidate&&ready)map.current?.easeTo({center:[candidate.lon,candidate.lat],duration:350})},[props.selected,ready])
 return <div className="map-surface" style={{position:'relative',minWidth:0}}><div ref={element} style={{position:'absolute',inset:0}}/>{props.layers.zones&&props.layers.zoneGuide!==false&&!props.businessData?.enabled&&props.mode==='navigate'&&<ZoneGuide features={props.zones.features} onHide={props.onHideZones} onHideIcon={props.onHideZoneGuide} onInspect={ready?id=>zoneOpener.current(id):undefined}/>} {props.mode!=='navigate'&&<div className="map-draw-hint" role="status">{props.mode==='polygon'?'Клик добавляет вершину контура':props.mode==='filter-center'?'Клик выбирает центр фильтра расстояния; локация не создаётся':props.mode.startsWith('move-')?'Клик перемещает выбранную точку':'Клик добавляет новую локацию'}<button type="button" onClick={props.onCancelDraw}>Вернуться к просмотру объектов</button></div>}{(error||!props.online)&&<div className="map-message">{error||(props.basemap?'Локальная подложка · '+props.basemap.name+' · локальные тайлы':'Подложка выключена · локальные аналитические слои доступны')}</div>}</div>
}
