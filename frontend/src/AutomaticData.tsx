import {useEffect,useRef,useState} from 'react'
import {useQuery,useQueryClient} from '@tanstack/react-query'
import {api,post} from './api'
import ErrorFeedback from './ErrorFeedback'
import {LayerInfographic} from './DataInfographics'
import {preparationNames as names} from './preparationLabels'
const states:Record<string,string>={waiting_dependency:'Ждёт исходных данных',no_public_provider:'Проверенного поставщика пока нет',scenario:'Сценарий вычислен',not_applicable:'Выберите место на карте',checking:'Проверка',fresh_cached:'Сохранённая версия свежая',checked:'Источники проверены',unsupported_scope:'Для территории пока нет поставщика',historical_model:'Модель с указанным годом',historical_aggregate:'Статистика с исходным периодом',calendar_valid_cached:'Календарь действителен',unavailable:'Данные недоступны',plan_preserved:'Фоновый план сохранён',queued:'Ожидает сбора',available:'Данные получены',empty_observed:'Ответ проверен, объектов не найдено',partial:'Частичный результат',completed:'Завершено',running:'Выполняется',failed:'Ошибка источника'}
export default function AutomaticData({projectId,candidateId,onPopulation,compact=false}:{projectId:string;candidateId?:string;onPopulation:(id:string)=>void;compact?:boolean}){
 const [error,setError]=useState<unknown>();const client=useQueryClient();const last=useRef('');const callback=useRef(onPopulation);callback.current=onPopulation
 const query=useQuery({queryKey:['automatic-data',projectId,candidateId],queryFn:()=>api<any>(`/automatic-data/status?project_id=${projectId}${candidateId?'&candidate_id='+candidateId:''}`),refetchInterval:10000})
 const browser=useQuery({queryKey:['automatic-browser-helper',projectId],queryFn:()=>api<any>(`/browser/status?project_id=${projectId}`),refetchInterval:30000})
 useEffect(()=>{let alive=true;post('/automatic-data/prepare',{project_id:projectId,candidate_id:candidateId||null}).then(()=>{if(alive){setError(undefined);void query.refetch()}}).catch(e=>{if(alive)setError(e)});return()=>{alive=false}},[projectId,candidateId])
 useEffect(()=>{callback.current(query.data?.population?.id??'')},[query.data?.population?.id,projectId,candidateId])
 useEffect(()=>{const job=query.data?.job;const stamp=JSON.stringify(job?.result?.layers??{});if(!job||last.current===job.id+stamp)return;last.current=job.id+stamp;for(const key of ['datasets','places','population-datasets','research-datasets','research-map','research-quality','source-health','demography-sources','household-density'])void client.invalidateQueries({queryKey:[key]})},[query.data?.job?.id,query.data?.job?.state,query.data?.job?.result])
 const job=query.data?.job
 return <details className={compact?'automatic-data-compact':'panel'} open={!compact} aria-label="Автоматическая подготовка данных"><summary>Данные и ограничения · {(error||query.error)?'Ошибка проверки':job?(['completed','partial'].includes(job.state)?'Проверено; см. доступность слоёв':states[job.state]??job.state):query.isPending?'Проверяем источники':'Фоновая подготовка'}</summary><div className="stack" style={{marginTop:12}}>
  <h3>Данные обновляются автоматически</h3><p className="muted">Источники и файлы указывать не нужно. Приложение проверяет даты и территорию, обращается к резервным источникам и сохраняет предыдущие версии при сбое. Сервер запускает весь план при создании проекта. Этапы выполняются независимо; новые данные и очередь проверяются каждую минуту. У каждого источника свой срок повтора, зависимости и ограничение запросов. Закрытие вкладки не останавливает сбор.</p>
  {query.data?.next_check_at&&<p className="muted">Следующая проверка: {new Date(query.data.next_check_at).toLocaleString('ru-RU')}</p>}
  {(error||query.error)&&<ErrorFeedback error={error??query.error}/>}
  {job?.state==='failed'&&(job.error?.message||job.result?.error)&&<ErrorFeedback error={job.error?.message??job.result?.error}/>}
  <p role="status">{job?`${states[job.state]??job.state} · ${job.progress}%`:query.isPending?'Проверяю рабочую зону…':'Подготовка поставлена в очередь'}</p>
  {browser.data?.helper&&!browser.data.helper.online&&<p className="muted">Ожидаем автоматическое подключение браузерного помощника. Он запускается вместе с Bestplaces, затем забирает сохранённые задания. Состояние worker и очереди показано в «Сбор данных по источникам».</p>}
  {job?.error&&<ErrorFeedback error={job.error.message}/>}
  {job?.result?.layers&&<LayerInfographic layers={job.result.layers} progress={job.progress}/>}
  {job?.result?.layers&&<details><summary>Качество и результаты по слоям</summary>{Object.entries(job.result.layers).map(([layer,r]:[string,any])=><div key={layer}><b>{names[layer]??layer}</b> · {states[r.status??r.state]??r.status??r.state??'Проверено'}{r.year&&` · ${r.year} год`}{r.reason&&<p className="muted">{r.reason}</p>}{r.note&&<p className="muted">{r.note}</p>}{r.attempts?.map((a:any,i:number)=><p key={i} className="muted">{a.source??a.url}: {states[a.status??a.state]??a.status??a.state}{a.error?.message?' · '+a.error.message:typeof a.error==='string'?' · '+a.error:''}</p>)}</div>)}</details>}
 </div></details>
}
