import {CategoryOptions} from './CategoryPicker'
import ErrorFeedback from './ErrorFeedback'
import {useEffect, useMemo, useRef, useState} from 'react'
import {useQuery} from '@tanstack/react-query'
import {api,post} from './api'
import {Button} from './components/ui/button'
import {useDateFormat} from './dateFormat'

type Props={projectId:string;candidates:any[];populationDatasetId:string;onNavigate:(p:[number,number])=>void;onData:(research:any)=>void;onOpenMap?:()=>void}
type LayerState={construction:boolean;footfall:boolean;search:boolean}
const fmt=(value:any)=>value==null||value===''?'нет данных':Number(value).toLocaleString('ru-RU',{maximumFractionDigits:1})
const localDateTime=()=>new Date(Date.now()-new Date().getTimezoneOffset()*60000).toISOString().slice(0,16)
const today=()=>{const d=new Date();return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,10)}
const gtfsClock=(seconds:number)=>`${String(Math.floor(seconds/3600)).padStart(2,'0')}:${String(Math.floor(seconds%3600/60)).padStart(2,'0')}`
const statusText:Record<string,string>={osm_construction_observed:'OSM: отмечен как строящийся',commissioned:'Введён в эксплуатацию',occupancy_started:'Началось заселение',commissioning_expected:'Ожидается ввод',under_construction:'Строится',planned:'Планируется'}
const kindText:Record<string,string>={footfall:'Измеренная проходимость',construction:'Строительство',demography:'Демография',sales:'Продажи',gtfs:'Расписание GTFS'}

export default function ResearchPanel({projectId,candidates,populationDatasetId,onNavigate,onData,onOpenMap}:Props){
 const formatDate=useDateFormat()
 const [error,setError]=useState(''),[busy,setBusy]=useState('')
 const [layers,setLayers]=useState<LayerState>(()=>{try{return {construction:false,footfall:false,search:false,...JSON.parse(localStorage.getItem('research-layers-'+projectId)??'{}')}}catch{return {construction:false,footfall:false,search:false}}})
 const [candidateId,setCandidateId]=useState(''),[destinationId,setDestinationId]=useState('')
 const [start,setStart]=useState(()=>localDateTime()),[end,setEnd]=useState(()=>new Date(Date.now()-new Date().getTimezoneOffset()*60000+15*60000).toISOString().slice(0,16))
 const [count,setCount]=useState(''),[method,setMethod]=useState('Ручной подсчёт у входа')
 const [kind,setKind]=useState('demography'),[source,setSource]=useState(''),[sourceUrl,setSourceUrl]=useState('')
 const [transitDate,setTransitDate]=useState(today),[transitTime,setTransitTime]=useState('09:00'),[transit,setTransit]=useState<any>()
 const [category,setCategory]=useState('pickup_point'),[search,setSearch]=useState<any>()
 const [attractiveness,setAttractiveness]=useState<Record<string,string>>({}),[times,setTimes]=useState<Record<string,string>>({}),[beta,setBeta]=useState('1'),[outside,setOutside]=useState('1'),[budget,setBudget]=useState(''),[demand,setDemand]=useState<any>()
 const [forecast,setForecast]=useState<any>(),[automaticDemand,setAutomaticDemand]=useState<any>()
 const onDataRef=useRef(onData);onDataRef.current=onData
 const datasets=useQuery({queryKey:['research-datasets',projectId],queryFn:()=>api<any>('/research/datasets?project_id='+encodeURIComponent(projectId))})
 const map=useQuery({queryKey:['research-map',projectId],queryFn:()=>api<any>('/research/map?project_id='+encodeURIComponent(projectId))})
 const quality=useQuery({queryKey:['research-quality',projectId],queryFn:()=>api<any>('/research/quality?project_id='+encodeURIComponent(projectId))})
 const prepared:any[]=datasets.data?.prepared_context??[]
 const demography=[...(datasets.data?.imported_demography??[]),...prepared.filter(d=>d.kind==='demography').flatMap(d=>(d.rows??[]).map((r:any)=>({...r,observed_at:d.observed_at,context_source:d.source})))]
 const construction=useMemo(()=>{
  const rows=prepared.filter(d=>d.kind==='construction').flatMap(d=>(d.rows??[]).map((r:any)=>({...r,context_source:d.source})))
  const mapped=map.data?.construction?.features?.map((f:any)=>f.properties)??[]
  const keys=new Set(rows.map((r:any)=>r.key))
  return [...rows,...mapped.filter((r:any)=>!keys.has(r.key))]
 },[prepared,map.data])
 const footfall=map.data?.footfall?.features?.map((f:any)=>f.properties)??[]
 const openConstruction=(r:any)=>{
  const next={...layers,construction:true};setLayers(next)
  localStorage.setItem('research-layers-'+projectId,JSON.stringify(next))
  onDataRef.current({construction:map.data?.construction,footfall:map.data?.footfall,search:{type:'FeatureCollection',features:(search?.rows??[]).map((row:any)=>({type:'Feature',geometry:row.geometry,properties:row}))},layers:next})
  onNavigate([Number(r.lon),Number(r.lat)])
 }
 useEffect(()=>{localStorage.setItem('research-layers-'+projectId,JSON.stringify(layers));onDataRef.current({construction:map.data?.construction,footfall:map.data?.footfall,search:{type:'FeatureCollection',features:(search?.rows??[]).map((r:any)=>({type:'Feature',geometry:r.geometry,properties:r}))},layers})},[map.data,layers,search,projectId])
 const run=async(name:string,action:()=>Promise<any>)=>{setError('');setBusy(name);try{return await action()}catch(e){setError(String(e));return undefined}finally{setBusy('')}}
 const saveFootfall=()=>run('footfall',async()=>{
  if(!candidateId)throw new Error('Выберите локацию проекта.')
  if(!count.trim()||!Number.isInteger(Number(count))||Number(count)<0)throw new Error('Введите целое неотрицательное число людей.')
  const row=await post<any>('/research/footfall',{project_id:projectId,candidate_id:candidateId,start:new Date(start).toISOString(),end:new Date(end).toISOString(),count:Number(count),method})
  await Promise.all([datasets.refetch(),map.refetch(),quality.refetch()]);setCount('');return row
 })
 const upload=async(file:File|undefined)=>{
  if(!file)return
  await run('upload',async()=>{if(!source.trim())throw new Error('Укажите источник набора данных.')
   const body=new FormData();body.append('kind',kind);body.append('source',source.trim());if(sourceUrl.trim())body.append('source_url',sourceUrl.trim());body.append('file',file)
   const result=await api<any>('/research/import?project_id='+encodeURIComponent(projectId),{method:'POST',body})
   await Promise.all([datasets.refetch(),map.refetch(),quality.refetch()]);return result
  })
 }
 const loadTransit=()=>run('transit',async()=>{
  if(!candidateId)throw new Error('Выберите начальную локацию.')
  const result=await post<any>('/research/transit',{project_id:projectId,candidate_id:candidateId,date:transitDate,time:transitTime,radius_m:500,destination_id:destinationId||null})
  setTransit(result);return result
 })
 const runSearch=()=>run('search',async()=>{
  if(!populationDatasetId)throw new Error('Слой населения ещё автоматически подготавливается.')
  const result=await post<any>('/research/search',{project_id:projectId,business_category:category,population_dataset_id:populationDatasetId,limit:20,radius_m:500})
  setSearch(result);setLayers(v=>({...v,search:true}));return result
 })
 const runDemand=()=>run('demand',async()=>{
  const selected=candidates.map(c=>({id:c.id,attractiveness:attractiveness[c.id],time:times[c.id],cost_type:'time',cost_unit:'minutes'}))
  if(selected.length<1)throw new Error('Добавьте локации в проект.')
  if(selected.some(r=>!r.attractiveness||!r.time))throw new Error('Заполните для каждой локации собственную привлекательность и время в пути.')
  const result=await post<any>('/research/demand',{project_id:projectId,candidates:selected,beta:Number(beta),outside_attractiveness:Number(outside),budget:budget.trim()?Number(budget):null})
  setDemand(result);return result
 })
 const runForecast=()=>run('forecast',async()=>{const result=await post<any>('/research/forecast?project_id='+encodeURIComponent(projectId),{});setForecast(result);return result})
 const toggle=(key:keyof LayerState)=>setLayers(v=>({...v,[key]:!v[key]}))
 const versions:any[]=datasets.data?.versions??[]
 const noDataText=(q:any,label:string)=>q.isLoading?`Загрузка: ${label}…`:q.isError?`Не удалось загрузить: ${label}.`:`${label} пока нет.`
 return <section className="panel stack" aria-label="Исследование и локальный контекст">
  <h3>Исследование</h3>
  <p className="muted">Источник, территория и период показываются рядом с показателями. Отсутствующие значения не заменяются нулями; предварительные сценарии не являются подтверждённым спросом.</p>
  {onOpenMap&&<div className="row research-map-action"><Button variant="outline" onClick={onOpenMap}>Открыть карту исследования</Button><p className="muted">Включённые ниже слои сохраняются и появятся в разделе «Карта».</p></div>}
  {(datasets.isLoading||map.isLoading||quality.isLoading)&&<p className="muted">Загрузка исследований и слоёв…</p>}
  {(datasets.isError||map.isError||quality.isError)&&<ErrorFeedback error={datasets.error??map.error??quality.error} onRetry={()=>{void datasets.refetch();void map.refetch();void quality.refetch()}}/>}
  {error&&<ErrorFeedback error={error}/>}
  <div className="stack"><h4>Проходимость и выручка по открытым данным</h4>
   <p>Автоматический сценарий использует население GHSL и наблюдаемых конкурентов OSM. Собственные замеры и продажи для него не нужны.</p>
   <p className="muted">Подтверждённые публичные замеры пешеходов возле помещений Ростова и Московского пока не подключены. Цветовой слой «Потенциал по POI» в «Сценарии размещения» показывает относительную концентрацию объектов. Население, пассажиропоток метро и количество остановок не являются измеренным потоком у входа.</p>
   <p className="muted">Проверенного прогноза выручки новой точки пока нет: публичные данные не дают локальную конверсию и продажи. Автоматический расчёт ниже оценивает охват жителей без суммы в рублях.</p>
  </div>

  <div className="stack"><h4>Региональный контекст</h4>
   {demography.length?<details><summary>Показатели и источники · {demography.length} записей</summary><div className="overflow"><table><thead><tr><th>Показатель</th><th>Значение</th><th>Период</th><th>Уровень территории</th><th>Территория / код</th><th>Источник</th></tr></thead><tbody>{demography.map((r:any,i:number)=><tr key={r.key??i}><td>{r.name}</td><td>{fmt(r.value)} {r.unit}</td><td>{r.period}</td><td>{r.territorial_level}</td><td>{r.territory_name}{r.territory_code?` · ОКТМО ${r.territory_code}`:''}</td><td><a href={r.source_url} target="_blank" rel="noreferrer">{r.context_source??r.source??'Источник'}</a></td></tr>)}</tbody></table></div></details>:<p className="muted">{noDataText(datasets,'Подготовленного демографического контекста')}</p>}
   <p className="muted">Подготовленные данные показывают только указанную территорию. Значение по области или всей Москве нельзя переносить на отдельный район.</p>
  </div>

  <div className="stack"><h4>Строительство</h4>
   <label className="row"><input type="checkbox" checked={layers.construction} onChange={()=>toggle('construction')}/>Показать геокодированные объекты на карте</label>
   {construction.length?<details><summary>Найденные объекты · {construction.length}</summary><div className="overflow"><table><thead><tr><th>Объект</th><th>Статус</th><th>Ввод / заселение</th><th>Квартиры</th><th>Карта</th><th>Источник</th></tr></thead><tbody>{construction.map((r:any,i:number)=><tr key={r.key??r.name+i}><td>{!r.name||/^Строительство OSM (way|node|relation)\//.test(r.name)?'Объект строительства':r.name}{r.address&&<div className="muted">{r.address}</div>}</td><td>{statusText[r.status]??r.status??'не указан'}{r.status_note&&<div className="muted">{r.status_note}</div>}</td><td>Ввод: {r.commissioning_date??'не указан'}<div className="muted">Заселение: {r.occupancy_date??'не указано'}</div></td><td>{r.planned_flats==null?'не указано':fmt(r.planned_flats)}</td><td>{r.lon!=null&&r.lat!=null?<Button size="sm" variant="outline" aria-label={`Показать строительство ${r.address??i+1} на карте`} onClick={()=>openConstruction(r)}>На карте</Button>:'Место не подтверждено'}</td><td>{r.source_url?<a href={r.source_url} target="_blank" rel="noreferrer">{r.source??r.context_source??'Источник'}</a>:r.source??'Источник не указан'}{r.observed_at&&<div className="muted">Наблюдалось: {formatDate(r.observed_at)}</div>}</td></tr>)}</tbody></table></div></details>:<p className="muted">{noDataText(datasets,'Записей о строительстве')}</p>}
   <p className="muted">На карту попадают только записи с координатами внутри проекта. Объекты без подтверждённого адреса остаются в списке.</p>
  </div>

  <div className="stack"><h4>Расписание общественного транспорта</h4>
   <div className="form-grid"><label>Начальная локация<select value={candidateId} onChange={e=>setCandidateId(e.target.value)}><option value="">Выберите точку</option>{candidates.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label><label>Конечная локация<select value={destinationId} onChange={e=>setDestinationId(e.target.value)}><option value="">Не искать поездку</option>{candidates.filter(c=>c.id!==candidateId).map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label><label>Дата поездки<input type="date" value={transitDate} onChange={e=>setTransitDate(e.target.value)}/></label><label>Время отправления<input type="time" value={transitTime} onChange={e=>setTransitTime(e.target.value)}/></label></div>
   <Button disabledReason={busy==='transit'?'Поиск рейсов выполняется.':'Выберите начальную локацию в этом блоке; при необходимости добавьте её на карте.'} disabled={busy==='transit'||!candidateId} onClick={loadTransit}>{busy==='transit'?'Поиск…':'Найти рейсы в радиусе 500 м'}</Button>
   {transit&&<><p className="muted">{transit.reason??transit.method}</p>{transit.departures?.length?<div className="overflow"><table><thead><tr><th>Время</th><th>Маршрут</th><th>Остановка</th><th>Пешком по дорожной сети</th></tr></thead><tbody>{transit.departures.map((r:any,i:number)=><tr key={r.trip_id+r.stop_id+i}><td>{r.departure_time}</td><td>{r.route_name??r.route_id}{r.direction&&<div className="muted">{r.direction}</div>}</td><td>{r.stop_name||r.stop_id}</td><td>{fmt(r.distance_m)} м · {fmt(r.seconds/60)} мин</td></tr>)}</tbody></table></div>:transit.status==='available'&&<p className="muted">В расписании нет найденных отправлений для этой даты, времени и радиуса.</p>}{transit.journeys?.length?<div className="stack"><b>Поездки · {transitDate}, время Europe/Moscow · до одной пересадки на той же остановке</b>{transit.journeys.map((r:any,i:number)=><p key={r.trip_id+i}>{r.legs?.map((leg:any)=>`${leg.route_name}: ${leg.origin_stop_id} → ${leg.destination_stop_id}`).join(' · ')} · {gtfsClock(r.departure_seconds)}–{gtfsClock(r.arrival_at_location_seconds)} · всего {fmt(r.total_seconds/60)} мин, пешком {fmt((r.access_seconds+r.egress_seconds)/60)} мин</p>)}</div>:transit.journeys&&<p className="muted">Поездок в пределах окна поиска не найдено.</p>}</>}
   <p className="muted">Расписание и резервные публичные версии проверяются автоматически. Календарь проверяется на выбранную дату; возможны изменения маршрутов после публикации. Подход по дорожной сети и одна пересадка на той же остановке учитываются. Запас на пересадку — 2 минуты, без realtime. Часы от 24:00 обозначают следующие сутки служебного дня.</p>
  </div>

  <div className="stack"><h4>Предварительный поиск территории</h4>
   <div className="form-grid"><label>Категория конкурентов<select value={category} onChange={e=>setCategory(e.target.value)}><CategoryOptions/></select></label><label>Радиус отбора<input value="500 м" readOnly/></label></div>
   <Button disabledReason={busy==='search'?'Поиск территорий выполняется.':'Дождитесь автоматической подготовки слоя населения текущей зоны.'} disabled={busy==='search'||!populationDatasetId} onClick={runSearch}>{busy==='search'?'Расчёт…':'Найти ячейки по населению и конкурентам'}</Button>
   {!populationDatasetId&&<p className="muted">Поиск включится после автоматической проверки слоя населения.</p>}
   {search&&<><p className="muted">{search.status==='no_data'?search.reason:`Рассмотрено ячеек: ${search.evaluated} · год слоя: ${search.population_year??'не указан'} · полнота каталога: неизвестна. ${search.method}`}</p>{search.rows?.length?<div className="overflow"><table><thead><tr><th>№</th><th>Население модели</th><th>Конкуренты</th><th>Показатель отбора</th><th>На карте</th></tr></thead><tbody>{search.rows.map((r:any,i:number)=><tr key={i}><td>{i+1}</td><td>{fmt(r.people_model)} чел.</td><td>{fmt(r.competitors)}</td><td>{fmt(r.screening_score)}</td><td><Button size="sm" variant="outline" onClick={()=>onNavigate([r.lon,r.lat])}>Перейти к ячейке</Button></td></tr>)}</tbody></table></div>:search.status!=='no_data'&&<p className="muted">Подходящих ячеек в выбранном слое нет.</p>}</>}
   <p className="muted">Это ранжирование ячеек по населению и ближайшим объектам каталога, не подтверждённый спрос и не оценка подходящего помещения.</p>
  </div>

  <div className="stack"><h4>Автоматический сценарий охвата</h4><p className="muted">Используются сохранённые население и конкуренты выбранной категории. Добавьте кандидат на карте; собственные замеры и продажи для этого сценария не нужны.</p><Button disabledReason={busy==='automatic-demand'?'Расчёт охвата выполняется.':!populationDatasetId?'Дождитесь автоматического выбора слоя населения.':'Добавьте хотя бы одну локацию кнопкой «Локация» на карте.'} disabled={!populationDatasetId||!candidates.length||busy==='automatic-demand'} onClick={()=>run('automatic-demand',async()=>{const result=await post<any>('/research/demand/automatic',{project_id:projectId,population_dataset_id:populationDatasetId,business_category:category,radius_m:2000});setAutomaticDemand(result);return result})}>Рассчитать потенциальный охват автоматически</Button>{automaticDemand&&<><p>{automaticDemand.reason??automaticDemand.note}</p>{automaticDemand.candidates&&<><p className="muted">Население модели: {fmt(automaticDemand.population_total)} · {automaticDemand.population_year}. Конкурентов: {automaticDemand.competitors}.</p><table><thead><tr><th>Кандидат</th><th>Распределённое население модели</th><th>Доля в рабочей зоне</th></tr></thead><tbody>{automaticDemand.candidates.map((r:any)=><tr key={r.id}><td>{r.name}</td><td>{fmt(r.allocated_residents_model)}</td><td>{fmt(r.share_of_study_population==null?null:r.share_of_study_population*100)}%</td></tr>)}</tbody></table><p className="muted">{automaticDemand.method}</p></>}</>}</div>
  {versions.length>0&&<details><summary>Сохранённые версии и расчёты ({versions.length})</summary>{versions.map((r:any)=><p key={r.id}>{kindText[r.kind]??r.kind} · {formatDate(r.created_at)} · {r.active?'последняя версия':'история'} · <a href={`/api/research/datasets/${r.id}/export?project_id=${projectId}`}>Скачать JSON</a></p>)}</details>}
  <div className="stack"><h4>Качество доступных данных</h4>
   {quality.data?<><p>Объектов каталога: {quality.data.records} · без адреса: {quality.data.missing_address} · без даты наблюдения: {quality.data.missing_date}</p><p>Предложения: {quality.data.offers.located_in_project} в проекте · {quality.data.offers.unresolved} без координат · {quality.data.offers.connected_count} подключённых объявлений из {quality.data.offers.source_count} источников.</p><p className="muted">{quality.data.note} Период аренды не указан у {quality.data.offers.unknown_rent_period??0} объявлений; они не входят в месячную ценовую карту. Возможных межисточниковых дублей: {quality.data.offers.possible_duplicate_offers?.length??0}. Полнота реального мира неизвестна.</p></>:<p className="muted">{noDataText(quality,'Сводки качества')}</p>}
  </div>
 </section>
}
