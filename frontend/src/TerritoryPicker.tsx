import ErrorFeedback from './ErrorFeedback'
import {useEffect,useRef,useState} from 'react'
import * as maplibregl from 'maplibre-gl'
import type {Map as GLMap,GeoJSONSource} from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import type {FeatureCollection,Geometry} from 'geojson'
import {api,post} from './api'
import {useQuery} from '@tanstack/react-query'
import {localBasemap} from './localBasemap'
import {Button} from './components/ui/button'

const EMPTY:FeatureCollection={type:'FeatureCollection',features:[]}
// Approximate navigation centres, never administrative boundaries or address geocoding.
const CITIES:[string,number,number][]=[['Москва',37.617,55.752],['Санкт-Петербург',30.315,59.939],['Казань',49.123,55.788],['Екатеринбург',60.598,56.838],['Новосибирск',82.921,55.03],['Нижний Новгород',44.005,56.327],['Краснодар',38.976,45.035],['Ростов-на-Дону',39.718,47.222],['Самара',50.1,53.195],['Уфа',55.959,54.735],['Пермь',56.229,58.011],['Воронеж',39.2,51.66],['Волгоград',44.516,48.708],['Омск',73.368,54.989],['Тюмень',65.535,57.153],['Челябинск',61.403,55.16],['Красноярск',92.893,56.015],['Иркутск',104.28,52.287],['Хабаровск',135.072,48.48],['Владивосток',131.886,43.115],['Калининград',20.453,54.711],['Архангельск',40.543,64.539],['Мурманск',33.085,68.971],['Махачкала',47.504,42.984],['Сочи',39.723,43.585],['Якутск',129.733,62.028]]
export type TerritoryPreview={territory:Geometry;analysis_crs:number;area_km2:number;method:string}
type Props={initial?:Geometry;city:string;onCity:(city:string)=>void;onResult:(result:TerritoryPreview|undefined)=>void}
export default function TerritoryPicker({initial,city,onCity,onResult}:Props){
 const container=useRef<HTMLDivElement>(null),map=useRef<GLMap|null>(null)
 const callbacks=useRef({onCity,onResult});callbacks.current={onCity,onResult}
 const [mode,setMode]=useState<'circle'|'polygons'>(initial?'polygons':'circle')
 const [center,setCenter]=useState<[number,number]>(),[radius,setRadius]=useState(1000)
 const [polygons,setPolygons]=useState<Geometry[]>(initial?[initial]:[]),[vertices,setVertices]=useState<number[][]>([])
 const [preview,setPreview]=useState<TerritoryPreview>(),[pending,setPending]=useState(false),[error,setError]=useState('')
 const localMaps=useQuery({queryKey:['local-basemaps-picker'],queryFn:()=>api<any[]>('/basemaps')})
 const cityCentre=CITIES.find(c=>c[0]===city)??CITIES[0]
 const localMap=localMaps.data?.find(b=>b.bounds[0]<=cityCentre[1]&&cityCentre[1]<=b.bounds[2]&&b.bounds[1]<=cityCentre[2]&&cityCentre[2]<=b.bounds[3])
 const [ready,setReady]=useState(false),[mapError,setMapError]=useState(''),[online,setOnline]=useState(true)
 const live=useRef({mode});live.current={mode}
 useEffect(()=>{
  maplibregl.setWorkerUrl(workerUrl)
  let instance:GLMap
  try{instance=new maplibregl.Map({container:container.current!,center:[37.617,55.752],zoom:11,
   locale:{'NavigationControl.ZoomIn':'Увеличить','NavigationControl.ZoomOut':'Уменьшить','NavigationControl.ResetBearing':'Сбросить поворот'},
   style:{version:8,sources:{},layers:[{id:'background',type:'background',paint:{'background-color':'#eaf0ee'}}]},
   attributionControl:{compact:false,customAttribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a> · контур РФ: Natural Earth'}})}catch{setMapError('Карта WebGL недоступна. Попробуйте другой браузер или задайте контур в дополнительных параметрах.');return}
  map.current=instance;instance.addControl(new maplibregl.NavigationControl(),'top-right')
  instance.getCanvas().setAttribute('aria-label','Карта выбора рабочей зоны')
  instance.on('load',()=>{
   instance.addSource('osm',{type:'raster',tiles:['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],tileSize:256,maxzoom:19})
   instance.addLayer({id:'osm',type:'raster',source:'osm',paint:{'raster-opacity':.85}})
   for(const id of ['russia','selected','draft'])instance.addSource(id,{type:'geojson',data:EMPTY})
   instance.addLayer({id:'russia-line',type:'line',source:'russia',paint:{'line-color':'#537d88','line-width':1.5}})
   instance.addLayer({id:'selected-fill',type:'fill',source:'selected',paint:{'fill-color':'#137d80','fill-opacity':.22}})
   instance.addLayer({id:'selected-line',type:'line',source:'selected',paint:{'line-color':'#137d80','line-width':2.5}})
   instance.addLayer({id:'draft-line',type:'line',source:'draft',filter:['==',['geometry-type'],'LineString'],paint:{'line-color':'#c05e37','line-width':2}})
   instance.addLayer({id:'draft-point',type:'circle',source:'draft',filter:['==',['geometry-type'],'Point'],paint:{'circle-color':'#c05e37','circle-radius':6,'circle-stroke-color':'white','circle-stroke-width':2}})
   api<FeatureCollection>('/map/russia').then(data=>{if(map.current===instance)(instance.getSource('russia') as GeoJSONSource).setData(data)}).catch(()=>{})
   if(initial){const points=(initial as any).coordinates.flat(initial.type==='MultiPolygon'?2:1);const bounds=new maplibregl.LngLatBounds();points.forEach((p:[number,number])=>bounds.extend(p));instance.fitBounds(bounds,{padding:45,maxZoom:14,duration:0})}
   setReady(true)
  })
  instance.on('click',event=>{const p:[number,number]=[event.lngLat.lng,event.lngLat.lat];if(live.current.mode==='circle')setCenter(p);else setVertices(v=>v.length<500?[...v,p]:v)})
  instance.on('error',()=>setMapError('Подложка недоступна. Выбор зоны и локальный контур России остаются доступны.'))
  instance.doubleClickZoom.disable()
  const resize=new ResizeObserver(()=>instance.resize());resize.observe(container.current!)
  return()=>{resize.disconnect();instance.remove();map.current=null}
 },[])
 useEffect(()=>{
  let cancelled=false;setPreview(undefined);callbacks.current.onResult(undefined);setError('')
  if((mode==='circle'&&!center)||(mode==='polygons'&&!polygons.length)){setPending(false);return}
  setPending(true)
  const timer=setTimeout(()=>post<TerritoryPreview>('/territories/preview',{mode,center:mode==='circle'&&center?{lon:center[0],lat:center[1]}:null,radius_m:radius,polygons:mode==='polygons'?polygons:[]})
   .then(result=>{if(!cancelled){setPreview(result);callbacks.current.onResult(vertices.length?undefined:result)}})
   .catch(e=>{if(!cancelled)setError(String(e))}).finally(()=>{if(!cancelled)setPending(false)}),350)
  return()=>{cancelled=true;clearTimeout(timer)}
 },[mode,center,radius,polygons,vertices.length])
 useEffect(()=>{
  const instance=map.current;if(!ready||!instance)return
  const selected:FeatureCollection={type:'FeatureCollection',features:preview?[{type:'Feature',geometry:preview.territory,properties:{}}]:polygons.filter(()=>mode==='polygons').map(geometry=>({type:'Feature',geometry,properties:{}}))}
  ;(instance.getSource('selected') as GeoJSONSource).setData(selected)
  const points=mode==='circle'?(center?[center]:[]):vertices
  const draft:FeatureCollection={type:'FeatureCollection',features:points.map(p=>({type:'Feature',geometry:{type:'Point',coordinates:p},properties:{}}))}
  if(points.length>1)draft.features.push({type:'Feature',geometry:{type:'LineString',coordinates:points},properties:{}})
  ;(instance.getSource('draft') as GeoJSONSource).setData(draft)
  instance.setLayoutProperty('osm','visibility',online?'visible':'none')
  localBasemap(instance,localMap,!online&&!!localMap)
  instance.getCanvas().style.cursor='crosshair'
 },[ready,preview,center,vertices,mode,online,polygons,localMap])
 const finish=()=>{if(vertices.length<3)return;setPolygons(p=>[...p,{type:'Polygon',coordinates:[[...vertices,vertices[0]]]}]);setVertices([])}
 const navigate=(value:string)=>{const row=CITIES.find(c=>c[0]===value);if(row){callbacks.current.onCity(row[0]);map.current?.jumpTo({center:[row[1],row[2]],zoom:11})}else if(value==='Россия')map.current?.jumpTo({center:[95,61],zoom:3})}
 return <section className="territory-picker stack" aria-label="Выбор рабочей зоны">
  <div className="form-grid"><label>Перейти к городу<select aria-label="Перейти к городу" value={CITIES.some(c=>c[0]===city)?city:'Другой город'} onChange={e=>navigate(e.target.value)}><option value="Другой город">Другой город — переместите карту</option><option value="Россия">Вся Россия</option>{CITIES.map(c=><option key={c[0]}>{c[0]}</option>)}</select></label><label>Способ выбора<select value={mode} onChange={e=>{setMode(e.target.value as typeof mode);setVertices([])}}><option value="circle">Точка с радиусом</option><option value="polygons">Один или несколько полигонов</option></select></label></div>
  {mode==='circle'?<div className="form-grid"><label>Радиус рабочей зоны, м<input type="number" min="10" max="20000" value={radius} onChange={e=>setRadius(Number(e.target.value))}/></label><p className="muted">Нажмите на карту, чтобы выбрать центр. Следующий клик перенесёт круг. Масштабируйте карту кнопками или колесом.</p></div>:<div className="stack"><p className="muted">Нажмите на карту для каждой вершины, затем завершите полигон. Можно добавить несколько участков: их объединение станет рабочей зоной.</p><div className="row" style={{flexWrap:'wrap'}}><Button type="button" disabledReason={polygons.length>=20?'Достигнут предел: 20 полигонов. Удалите лишний перед добавлением.':'Поставьте на карте минимум три вершины, затем завершите полигон.'} disabled={vertices.length<3||polygons.length>=20} onClick={finish}>Завершить полигон ({vertices.length})</Button><Button type="button" variant="outline" disabledReason={'Нет отмеченных вершин для отмены.'} disabled={!vertices.length} onClick={()=>setVertices(v=>v.slice(0,-1))}>Убрать вершину</Button><Button type="button" variant="outline" disabledReason={'Завершённые полигоны ещё не добавлены.'} disabled={!polygons.length} onClick={()=>setPolygons(p=>p.slice(0,-1))}>Убрать последний полигон</Button><span className="muted">Участков: {polygons.length}</span></div></div>}
  <div className="territory-map"><div ref={container} style={{position:'absolute',inset:0}}/>{mapError&&<div className="map-message">{mapError}</div>}</div>
  <div className="row" style={{flexWrap:'wrap'}}><label className="row"><input type="checkbox" checked={online} onChange={e=>{setOnline(e.target.checked);setMapError('')}}/>Улицы OpenStreetMap · интернет</label><span className="muted">{localMap?'При выключенном интернете: '+localMap.name:'Локальная подложка этого города не подготовлена'}</span><Button type="button" variant="ghost" onClick={()=>{setCenter(undefined);setPolygons([]);setVertices([])}}>Очистить выбор</Button></div>
  {error&&<ErrorFeedback error={error}/>}
  <p className="muted" aria-live="polite">{pending?'Проверяем контур…':vertices.length?'Завершите текущий полигон перед сохранением.':preview?`Рабочая зона: ${preview.area_km2.toLocaleString('ru-RU',{maximumFractionDigits:2})} км². Контур проверен, система координат подобрана автоматически.`:'Выберите рабочую зону на карте.'}</p>
 </section>
}
