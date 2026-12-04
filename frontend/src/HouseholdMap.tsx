import {useEffect,useMemo,useRef,useState} from 'react'
import * as maplibregl from 'maplibre-gl'
import {type FeatureCollection, type Geometry} from 'geojson'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'

type Props={features:any[];rows:any[];mode:'density'|'count';min:number;max:number;label:string;onSelect:(row:any)=>void}
maplibregl.setWorkerUrl(workerUrl)

function coordinates(geometry:Geometry|undefined):number[][]{
  if(!geometry)return []
  const out:number[][]=[]
  const visit=(value:any)=>{if(Array.isArray(value)&&typeof value[0]==='number'&&typeof value[1]==='number')out.push(value);else if(Array.isArray(value))value.forEach(visit)}
  visit((geometry as any).coordinates)
  return out
}
function colour(value:number,min:number,max:number){
  const t=Math.max(0,Math.min(1,(value-min)/(max-min||1)))
  return `rgb(${Math.round(34+210*t)},${Math.round(125-80*t)},${Math.round(145-65*t)})`
}
export default function HouseholdMap({features,rows,mode,min,max,label,onSelect}:Props){
  const element=useRef<HTMLDivElement>(null),map=useRef<maplibregl.Map|null>(null),popup=useRef<maplibregl.Popup|null>(null)
  const latest=useRef({rows,mode,label,onSelect});latest.current={rows,mode,label,onSelect}
  const [ready,setReady]=useState(false)
  const fitted=useRef('')
  const [base,setBase]=useState(true),[borders,setBorders]=useState(true),[opacity,setOpacity]=useState(0.45),[error,setError]=useState('')
  const data=useMemo<FeatureCollection>(()=>({type:'FeatureCollection',features:features.map((f:any,i:number)=>{const row=rows.find(r=>r.i===i);if(!row)return null;const value=mode==='density'?row.density:row.households;return {...f,properties:{...(f.properties??{}),household_index:i,household_value:value,household_type:label,households:row.households,people:row.people,area_m2:row.area}}}).filter(Boolean) as any}),[features,rows,mode,label])
  useEffect(()=>{
    if(!element.current)return
    let instance:maplibregl.Map
    try{instance=new maplibregl.Map({container:element.current,center:[37.62,55.75],zoom:10,locale:{'NavigationControl.ZoomIn':'Увеличить','NavigationControl.ZoomOut':'Уменьшить','NavigationControl.ResetBearing':'Сбросить поворот','AttributionControl.ToggleAttribution':'Показать источники карты'},style:{version:8,sources:{},layers:[{id:'background',type:'background',paint:{'background-color':'#edf4f2'}}]},attributionControl:{compact:true,customAttribution:'© OpenStreetMap contributors'}})}catch{setError('Карта недоступна в этом браузере.');return}
    map.current=instance;instance.addControl(new maplibregl.NavigationControl(),'top-right')
    instance.on('load',()=>{
      instance.addSource('household-osm',{type:'raster',tiles:['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],tileSize:256,minzoom:0,maxzoom:19})
      instance.addSource('households',{type:'geojson',data:{type:'FeatureCollection',features:[]}})
      // The raster must be above the opaque background layer; inserting it before
      // background hides every tile behind the solid map background.
      instance.addLayer({id:'household-osm',type:'raster',source:'household-osm',layout:{visibility:base?'visible':'none'},paint:{'raster-opacity':.82}})
      instance.addLayer({id:'households-fill',type:'fill',source:'households',paint:{'fill-color':'#227d91','fill-opacity':opacity}})
      instance.addLayer({id:'households-line',type:'line',source:'households',paint:{'line-color':'#ffffff','line-width':.7,'line-opacity':borders?0.9:0}})
      instance.on('click','households-fill',event=>{const p=(event.features?.[0]?.properties??{}) as any;const current=latest.current;const row=current.rows.find(r=>r.i===Number(p.household_index));const value=Number(p.household_value);const root=document.createElement('div');const number=(v:unknown)=>v!=null&&Number.isFinite(Number(v))?Number(v).toLocaleString('ru-RU',{maximumFractionDigits:1}):'нет данных';for(const text of [current.label,`${current.mode==='density'?'Плотность':'Домохозяйства'}: ${number(value)}`,`Население: ${number(p.people)}`,`Площадь: ${number(p.area_m2)} м²`,`Источник: ${p.source??"не указан"} · слой ${p.year??"не указан"} года`,row?.method==='model'?'Сценарная оценка по населению; это не перепись домохозяйств.':'Готовые значения из пространственного источника.']){const line=document.createElement('p');line.textContent=text;root.appendChild(line)}popup.current?.remove();popup.current=new maplibregl.Popup({closeButton:true,maxWidth:'280px'}).setLngLat(event.lngLat).setDOMContent(root).addTo(instance);if(row)current.onSelect(row)})
      instance.on('mouseenter','households-fill',()=>{instance.getCanvas().style.cursor='pointer'})
      instance.on('mouseleave','households-fill',()=>{instance.getCanvas().style.cursor=''})
      setReady(true)
    })
    return()=>{popup.current?.remove();instance.remove();map.current=null}
  },[])
  useEffect(()=>{
    const instance=map.current;if(!ready||!instance)return
    ;(instance.getSource('households') as maplibregl.GeoJSONSource).setData(data)
    const top=max>min?max:min+1,mid=(min+top)/2
    instance.setPaintProperty('households-fill','fill-color',['interpolate',['linear'],['get','household_value'],min,colour(min,min,top),mid,colour(mid,min,top),top,colour(top,min,top)])
    const points=data.features.flatMap((f:any)=>coordinates(f.geometry))
    const signature=points.length?JSON.stringify([points.length,points[0],points[points.length-1]]):''
    if(points.length&&signature!==fitted.current){const b=points.reduce((acc,p)=>acc.extend(p as [number,number]),new maplibregl.LngLatBounds(points[0] as [number,number],points[0] as [number,number]));instance.fitBounds(b,{padding:35,maxZoom:15,duration:0});fitted.current=signature}
    popup.current?.remove()
  },[data,min,max,ready])
  useEffect(()=>{const instance=map.current;if(!ready||!instance)return;instance.setLayoutProperty('household-osm','visibility',base?'visible':'none');instance.setPaintProperty('households-line','line-opacity',borders?.9:0);instance.setPaintProperty('households-fill','fill-opacity',opacity)},[ready,base,borders,opacity])
  if(error)return <div className="household-map-error">{error}</div>
  return <div className="household-map-shell"><div ref={element} className="household-map-canvas" role="region" aria-label="Географическая карта плотности домохозяйств"/><div className="household-layer-controls"><label><input type="checkbox" checked={base} onChange={e=>setBase(e.target.checked)}/> Подложка OSM</label><label><input type="checkbox" checked={borders} onChange={e=>setBorders(e.target.checked)}/> Границы ячеек</label><label>Непрозрачность слоя <input type="range" min="0.2" max="1" step="0.05" value={opacity} onChange={e=>setOpacity(Number(e.target.value))}/></label></div>{rows.length>0&&<div className="household-legend"><span>{min.toLocaleString('ru-RU',{maximumFractionDigits:1})}</span><i style={{background:colour(min,min,max)}}/><i style={{background:colour((min+max)/2,min,max)}}/><i style={{background:colour(max,min,max)}}/><span>{max.toLocaleString('ru-RU',{maximumFractionDigits:1})} {mode==='density'?'на км²':''}</span></div>}</div>
}
