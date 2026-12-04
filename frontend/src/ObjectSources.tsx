import {Button} from './components/ui/button'
export const sourceNames:Record<string,string>={osm:'OpenStreetMap',yandex_browser:'Яндекс Карты',manual:'Ручная правка',overture:'Overture',alltheplaces:'AllThePlaces',vkusvill:'ВкусВилл'}
const fieldNames:Record<string,string>={name:'Название',address:'Адрес',phone:'Телефон',website:'Сайт',opening_hours:'Часы работы',description:'Описание',lon:'Долгота',lat:'Широта',provider_category:'Категория источника'}
function text(v:any){return v==null?'Не указано':typeof v==='object'?JSON.stringify(v):String(v)}
function safeUrl(v:any){try{const u=new URL(v);return ['http:','https:'].includes(u.protocol)&&!u.username&&!u.password?u.href:undefined}catch{return undefined}}
export default function ObjectSources({record,onUndo}:{record:any;onUndo?:(id:string)=>void}){
 const sources=record.sources??[{source_id:record.source_id,source_url:record.source_url}],members=record.merged_members??[]
 return <section className="stack" aria-label="Объединённые данные объекта">
  {members.length>0&&<b>Объединено {members.length+1} записей · один объект в статистике</b>}
  {record.phone&&<p>Телефон: {record.phone}</p>}{record.opening_hours&&<p>Часы работы: {record.opening_hours}</p>}
  {safeUrl(record.website)&&<a href={safeUrl(record.website)} target="_blank" rel="noreferrer">Сайт организации</a>}
  {record.description&&<p>{record.description}</p>}
  <div className="row">{sources.map((s:any,i:number)=><span key={s.observation_id??i}>{safeUrl(s.source_url)?<a href={safeUrl(s.source_url)} target="_blank" rel="noreferrer">{sourceNames[s.source_id]??s.source_id}</a>:sourceNames[s.source_id]??s.source_id}</span>)}</div>
  {Object.keys(record.field_sources??{}).length>0&&<details><summary>Откуда взяты поля</summary>{Object.entries(record.field_sources).filter(([key])=>fieldNames[key]).map(([key,value]:[string,any])=><p className="muted" key={key}>{fieldNames[key]}: {sourceNames[value.source_id]??value.source_id}{value.observed_at?` · получено ${new Date(value.observed_at).toLocaleDateString('ru-RU',{timeZone:'Europe/Moscow'})}`:''}</p>)}</details>}
  {Object.keys(record.field_conflicts??{}).length>0&&<details><summary>Различающиеся значения источников</summary><p className="muted">Различия сохранены. Основное значение не заменяется автоматически; ручная правка имеет приоритет.</p>{Object.entries(record.field_conflicts).map(([key,values]:[string,any])=><div key={key}><b>{fieldNames[key]??key}</b>{values.map((v:any,i:number)=><p key={i}>{sourceNames[v.source_id]??v.source_id}: {text(v.value)}</p>)}</div>)}</details>}
  {onUndo&&members.map((m:any)=><Button key={m.id} size="sm" variant="outline" onClick={()=>onUndo(m.id)}>Отменить объединение: {sourceNames[m.source_id]??m.source_id} · {m.name}</Button>)}
 </section>
}
