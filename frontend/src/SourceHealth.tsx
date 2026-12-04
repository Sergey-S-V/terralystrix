import {useQuery} from '@tanstack/react-query'
import {api} from './api'
import HelpTip from './HelpTip'

const labels:Record<string,string>={available:'Доступен',rejected:'Отклонён',incomplete:'Неполный'}
const sourceName=(id:string)=>({osm:'OpenStreetMap',yandex_browser:'Яндекс · браузерный сбор',population:'Население',rosstat:'Росстат',overture:'Overture',alltheplaces:'AllThePlaces'} as Record<string,string>)[id]??id

export default function SourceHealth({projectId}:{projectId:string}){
 const query=useQuery({queryKey:['source-health',projectId],queryFn:()=>api<any>(`/source-health?project_id=${projectId}`),staleTime:30000,refetchInterval:60000})
 const events=useQuery({queryKey:['source-events',projectId],queryFn:()=>api<any>(`/source-events?project_id=${projectId}`),staleTime:30000,refetchInterval:60000})
 const schedule=useQuery({queryKey:['automation-status',projectId],queryFn:()=>api<any>(`/automation/status?project_id=${projectId}`),staleTime:30000,refetchInterval:60000})
 return <div className="panel stack" aria-label="Автоматическая проверка источников">
  <div className="field-head"><div><h3>Автоматическая проверка источников <HelpTip>Система сама проверяет опубликованные версии: статус, наличие покрытия, обязательные поля и свежесть. Ручной ввод источников не требуется; пригодная активная версия выбирается сборщиком автоматически.</HelpTip></h3><p className="muted">Проверка обновляется раз в минуту и используется как диагностика перед выбором fallback.</p></div><span className="pill">Готовых: {query.data?.usable_active??'…'}</span></div>
  {query.isPending&&<p className="muted">Проверяю источники…</p>}
  {query.error&&<p className="error">Не удалось получить реестр источников: {String(query.error)}</p>}
  {schedule.data&&<p className="muted">Автообновление OSM: последняя версия {schedule.data.last_dataset_at?new Date(schedule.data.last_dataset_at).toLocaleString('ru-RU'):'ещё не загружена'} · следующая проверка {new Date(schedule.data.next_check_at).toLocaleString('ru-RU')} · последнее задание: {schedule.data.latest_job?.state??'нет'}</p>}
  {query.data?.sources?.length===0&&<p className="muted">Опубликованных версий пока нет. После автоматического сбора они появятся здесь.</p>}
  <div className="overflow"><table><thead><tr><th>Источник</th><th>Версия</th><th>Статус</th><th>Свежесть</th><th>Причина</th></tr></thead><tbody>{query.data?.sources?.map((s:any)=><tr key={s.id}><td><b>{sourceName(s.source_id)}</b><p className="muted">{s.active?'Активная версия':'Архивная версия'}</p></td><td>{s.id.slice(0,8)}</td><td><span className="pill">{labels[s.quality.quality_status]??s.quality.quality_status}</span></td><td>{s.quality.freshness_days==null?'Дата не сообщена':`${s.quality.freshness_days} дн.`}</td><td>{s.quality.reasons?.length?s.quality.reasons.join(', '):'Проверка пройдена'}</td></tr>)}</tbody></table></div>
  <details><summary>Журнал причин исключения ({events.data?.count??'…'})</summary>{events.data?.events?.length?events.data.events.map((event:any,index:number)=><p className="muted" key={index}><b>{sourceName(event.source_id)}</b> · {event.status} · {event.reasons?.join(', ')??'без причины'}</p>):<p className="muted">Нет активных причин исключения.</p>}</details>
 </div>
}
