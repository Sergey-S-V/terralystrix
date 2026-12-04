import {useState} from 'react'
import {useQuery} from '@tanstack/react-query'
import {api,post,categories} from './api'
import {Modal} from './Forms'
import {Button} from './components/ui/button'
import ErrorFeedback from './ErrorFeedback'

const sourceNames:Record<string,string>={osm:'OpenStreetMap',yandex_browser:'Яндекс Карты',overture:'Overture',alltheplaces:'AllThePlaces',vkusvill:'ВкусВилл'}
const reasons:Record<string,string>={different_business_types:'Разные виды деятельности',different_brands:'Разные бренды',different_addresses:'Адреса различаются',different_units:'Разные помещения или входы',different_phones:'Контактные данные различаются'}
type Run=(action:()=>Promise<unknown>,success?:string)=>Promise<void>
function Details({record}:{record:any}){
 return <><b>{record.name||'Без названия'}</b><p>{record.address||'Адрес не указан в источнике'}</p><p className="muted">{(record.categories??[]).map((c:string)=>categories[c]??c).join(' · ')} · {sourceNames[record.source_id]??record.source_id??'Источник не указан'}</p>{record.distance_m!=null&&<p className="muted">{Math.round(record.distance_m)} м по прямой от основного объекта</p>}{record.phone&&<p className="muted">Телефон: {record.phone}</p>}</>
}
export default function MergeForm({record,onClose,run}:{record:any;onClose:()=>void;run:Run}){
 const [search,setSearch]=useState(''),[secondary,setSecondary]=useState<any>(),[confirmed,setConfirmed]=useState(false),[busy,setBusy]=useState(false),[showNearby,setShowNearby]=useState(false),[error,setError]=useState('')
 const query=useQuery({queryKey:['merge-options',record.id,search],queryFn:()=>api<any>(`/places/${record.id}/merge-options?search=${encodeURIComponent(search)}`)})
 const cards=(query.data?.candidates??[]).filter((card:any)=>showNearby||search.trim()||card.matching.possible)
 const choose=(card:any)=>{setSecondary(card);setConfirmed(false);setError('')}
 const merge=async()=>{setBusy(true);setError('');try{await post(`/places/${record.id}/merge?secondary_id=${encodeURIComponent(secondary.id)}`,{});await run(async()=>{},'Дубль объединён; исходные записи сохранены');onClose()}catch(e){setError(String(e))}finally{setBusy(false)}}
 const separate=async(id:string)=>{setBusy(true);setError('');try{await post(`/places/${encodeURIComponent(id)}/unmerge`,{});setSecondary(undefined);setConfirmed(false);await run(async()=>{},'Объединение отменено');await query.refetch()}catch(e){setError(String(e))}finally{setBusy(false)}}
 return <Modal title="Проверка похожих объектов" onClose={onClose} wide><div className="stack">
  <section className="panel stack" aria-label="Основной объект"><h3>Объект, карточку которого вы открыли</h3><Details record={record}/></section>
  <p className="muted">Уверенные совпадения обрабатываются автоматически. Здесь можно проверить оставшиеся записи в пределах 500 м. Близость, одинаковый бренд или общий телефон сами по себе не доказывают дубль.</p>
  <label>Найти вторую организацию по названию<input value={search} maxLength={100} placeholder="Название среди ближайших объектов" disabled={busy} onChange={e=>{setSearch(e.target.value);setSecondary(undefined);setConfirmed(false)}}/></label>
  {query.isPending?<p role="status">Ищем ближайшие записи…</p>:query.error?<ErrorFeedback error={String(query.error)} onRetry={()=>void query.refetch()}/>:<>
   <label className="row"><input type="checkbox" disabled={busy} checked={showNearby} onChange={e=>{setShowNearby(e.target.checked);setSecondary(undefined);setConfirmed(false)}}/>Показать также соседние организации без признаков совпадения</label><p className="muted">{cards.length} записей для проверки{query.data.truncated?' · показаны первые 50; уточните название':''}</p>
   {!cards.length&&<p>Похожих записей по этому запросу не найдено. Можно изменить название или включить соседние организации. Если это разные объекты, объединение не требуется.</p>}
   <div className="grid-two" style={{maxHeight:260,overflowY:'auto'}} role="group" aria-label="Выбор второй организации">{cards.map((card:any)=><button type="button" disabled={busy} className={'list-item'+(secondary?.id===card.id?' selected':'')} aria-pressed={secondary?.id===card.id} key={card.id} onClick={()=>choose(card)}><Details record={card}/><p className="muted">{card.matching.confident?'Есть независимые признаки совпадения':card.matching.possible?'Похожая запись — нужна проверка':'Объект рядом — совпадение не подтверждено'}{card.matching.reason?' · '+(reasons[card.matching.reason]??'Есть различия в данных'):''}</p></button>)}</div>
   {!!query.data.merged.length&&<section className="panel stack"><h3>Уже присоединённые записи</h3>{query.data.merged.map((member:any)=><div className="stack" key={member.id}><Details record={member}/><Button type="button" variant="outline" disabled={busy} onClick={()=>separate(member.id)}>Отделить запись {member.name}</Button></div>)}</section>}
  </>}
  {secondary&&<section className="panel stack" aria-label="Выбранный второй объект"><h3>Выбрана вторая запись</h3><Details record={secondary}/><p className="notice">После объединения на карте останется одна организация. Наблюдения обоих источников сохранятся. Отменить объединение можно через список присоединённых записей.</p><label className="row"><input type="checkbox" disabled={busy} checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>Я проверил, что это одна организация, а не разные филиалы или соседние помещения</label></section>}
  {error&&<ErrorFeedback error={error}/>}<Button type="button" disabled={busy||!secondary||!confirmed} disabledReason={busy?'Сохраняем изменение.':!secondary?'Выберите вторую организацию карточкой.':'Подтвердите, что записи описывают одну организацию.'} onClick={merge}>{busy?'Сохраняем…':'Объединить подтверждённый дубль'}</Button>
 </div></Modal>
}
