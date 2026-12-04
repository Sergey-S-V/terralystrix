import {zoneInfo} from './zoneInfo'
import {useState} from 'react'
import {Info,X} from 'lucide-react'
export default function ZoneGuide({features,onHide,onInspect,onHideIcon}:{features:any[];onHide?:()=>void;onInspect?:(id:string)=>void;onHideIcon?:()=>void}){
 const [open,setOpen]=useState(false)
 if(!features.length)return null
 const labels=[...new Set(features.map(f=>zoneInfo(f.properties??{}).title))]
 return <section className="map-zone-guide" aria-label="Пояснение зелёного контура"><button className="zone-info-trigger" aria-label="Пояснение зоны доступности" aria-expanded={open} onClick={()=>setOpen(!open)}><Info size={21}/></button>{open&&<div className="zone-info-content"><b>{labels.join(' / ')}</b><button aria-label="Закрыть пояснение зоны" onClick={()=>setOpen(false)}><X size={16}/></button><p>Зелёный контур — зона для подсчёта населения и объектов. Нажмите внутри неё, чтобы узнать параметры и показатели.</p>{features.length>1&&<p>Зон на карте: {features.length}. При пересечении можно выбрать нужную.</p>}<p>Это сохранённый расчёт. Изменение настроек не меняет контур; выполните новый расчёт справа.</p>{onInspect&&features.map(f=><button type="button" key={f.properties.candidate_id} onClick={()=>onInspect(f.properties.candidate_id)}>Параметры зоны · {f.properties.name}</button>)}{onHide&&<button type="button" onClick={onHide}>Скрыть контуры</button>}{onHideIcon&&<button type="button" onClick={onHideIcon}>Скрыть иконку пояснения</button>}<p>Вернуть иконку можно в «Слои и легенда».</p></div>}</section>
}
