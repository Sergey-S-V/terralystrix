import {useEffect,useMemo,useRef,useState} from 'react'
import {useQuery} from '@tanstack/react-query'
import {api,post} from './api'
import HelpTip from './HelpTip'
import HouseholdMap from './HouseholdMap'
import {Button} from './components/ui/button'
import {householdRows,validCount,usableHouseholdPopulation} from './householdValues'

type Props={projectId:string;populationDatasetId:string}
const TYPES=[['total','Все домохозяйства'],['single','Один человек'],['couple','Пара без детей'],['family','С детьми'],['large_family','Многодетные'],['senior','Пожилые']] as const
const fmt=(v:number)=>v.toLocaleString('ru-RU',{maximumFractionDigits:1})

export default function HouseholdDensity({projectId,populationDatasetId}:Props){
 const [type,setType]=useState('total');const [mode,setMode]=useState<'density'|'count'>('density');const [selected,setSelected]=useState<any>()
 const mapSection=useRef<HTMLDivElement>(null)
 const requested=useRef(false)
 const [prepareError,setPrepareError]=useState('')
 useEffect(()=>{requested.current=false;setType('total');setSelected(undefined);setPrepareError('')},[projectId])
 const datasets=useQuery({queryKey:['population-datasets',projectId],queryFn:()=>api<any[]>(`/population/datasets?project_id=${projectId}`),enabled:!!projectId})
 const preparation=useQuery({queryKey:['household-preparation',projectId],queryFn:()=>api<any>(`/automatic-data/status?project_id=${projectId}`),enabled:!!projectId,refetchInterval:2000})
 const officialSources=useQuery({queryKey:['demography-sources',projectId],queryFn:()=>api<any>(`/demography/sources?project_id=${projectId}`),enabled:!!projectId,staleTime:60000})
 const ordered=(datasets.data??[]).slice().sort((a:any,b:any)=>String(b.observed_at??b.year??'').localeCompare(String(a.observed_at??a.year??'')))
 const candidates=populationDatasetId?[...(ordered.filter((d:any)=>d.id===populationDatasetId)),...ordered.filter((d:any)=>d.id!==populationDatasetId)]:ordered
 const q=useQuery({queryKey:['household-density',projectId,candidates.map((d:any)=>d.id).join(',')],queryFn:async()=>{let last:any;for(const d of candidates){try{const result=await api<any>(`/mvp/overlays?project_id=${projectId}&population_dataset_id=${d.id}`);if(usableHouseholdPopulation(result.population))return {...result,__selected_dataset:d};last=new Error('В этом слое нет валидных ячеек населения; проверены резервные слои')}catch(e){last=e}}throw last??new Error('Доступных демографических источников нет')},enabled:!!candidates.length})
 const selectedDataset=q.data?.__selected_dataset??candidates[0];const features=q.data?.population?.features??[]
 const householdBasis=officialSources.data?.scenario_household_basis;const basisValue=validCount(householdBasis?.value);const householdSize=Number.isFinite(basisValue)&&basisValue>0?basisValue:2.5
 useEffect(()=>setSelected(undefined),[selectedDataset?.id,householdSize])
 const [key,label]=TYPES.find(x=>x[0]===type)??TYPES[0]
 const rows:any[]=useMemo(()=>householdRows(features,key,householdSize),[features,key,householdSize])
 const availableTypes=useMemo(()=>new Set(TYPES.filter(([name])=>householdRows(features,name,householdSize).length>0).map(([name])=>name)),[features,householdSize])
 const values=rows.map((r:any)=>mode==='density'?r.density:r.households).filter(Number.isFinite);const min=values.length?Math.min(...values):0,max=values.length?Math.max(...values):0
 const official=rows.length>0&&rows.every((r:any)=>r.method==='source');const total=rows.reduce((s:number,r:any)=>s+r.households,0);const avg=rows.length?total/rows.length:0
 useEffect(()=>{if(!datasets.isPending&&!datasets.isError&&!candidates.length&&preparation.data&&!preparation.data.job&&!requested.current){requested.current=true;void post('/automatic-data/prepare',{project_id:projectId}).catch(e=>setPrepareError(e.message))}},[candidates.length,datasets.isPending,datasets.isError,preparation.data,projectId])
 const job=preparation.data?.job;const progress=Math.max(0,Math.min(100,Number(job?.progress??0)));const jobText=job?`${({queued:'Ожидает запуска',running:'Собирает данные',waiting_retry:'Ожидает повторной попытки',waiting_browser:'Ожидает браузерный сбор',finalizing:'Публикует результат',completed:'Проверка завершена',partial:'Частичный результат',failed:'Ошибка источника'} as Record<string,string>)[job.state]??job.state}`:'Подготовка ставится в очередь'
 return <div className="page stack"><div className="field-head"><div><h2>Плотность домохозяйств <HelpTip>Карта показывает число домохозяйств выбранного типа на км². При наличии прямых пространственных значений используется источник; иначе общий тип оценивается по населению и среднему размеру домохозяйства.</HelpTip></h2><p className="muted">{official?'Готовые значения из пространственного слоя':'Пространственная оценка по населению'} · слой {q.data?.population?.year??'…'} года</p><Button className="household-map-jump" variant="outline" disabled={!rows.length} disabledReason="Дождитесь загрузки валидного слоя; при ошибке повторите загрузку ниже." onClick={()=>mapSection.current?.scrollIntoView({behavior:'smooth',block:'start'})}>К карте домохозяйств</Button></div></div>
  {(officialSources.isError||prepareError)&&<p role="alert" className="notice">{prepareError||'Не удалось проверить официальную основу сценария. Пока используется допущение 2,5 человека на домохозяйство.'}</p>}
  {datasets.isError||q.isError?<div className="panel"><p role="alert">Слой не загружен: {(datasets.error??q.error)?.message}. Это ошибка получения данных, а не нулевое население.</p><button onClick={()=>{void datasets.refetch();if(candidates.length)void q.refetch()}}>Повторить загрузку</button></div>:datasets.isLoading||q.isLoading?<p role="status">Загрузка слоя…</p>:!candidates.length?<div className="panel stack"><h3>Демографический слой готовится автоматически</h3>{preparation.isError?<p role="alert">Не удалось получить состояние подготовки: {preparation.error.message}</p>:<p role="status">{jobText} · {progress}% выполнения проверки</p>}<div className="progress-track"><span style={{width:progress+'%'}}/></div><p className="muted">Воркер проверяет население, демографический контекст и резервные источники. Пустые результаты не используются как данные. После публикации слой появится здесь автоматически.</p>{job?.error?.message&&<p className="error">{job.error.message}</p>}{job?.result?.layers&&<details><summary>Этапы сбора</summary>{Object.entries(job.result.layers).map(([layer,value]:[string,any])=><p key={layer} className="muted"><b>{layer}</b>: {value.status??value.state??'проверяется'}{value.reason?' · '+value.reason:''}</p>)}</details>}</div>:<>
   <details className="panel household-help"><summary>Как пользоваться картой</summary><h3>Как пользоваться картой <HelpTip>Каждая ячейка привязана к своим координатам. Подложка нужна для сопоставления плотности с улицами, домами и рабочей зоной.</HelpTip></h3><ol className="muted"><li>Выберите тип домохозяйства и показатель.</li><li>Используйте подложку OSM и прозрачность, чтобы сравнить слой с улицами и домами.</li><li>Нажмите на ячейку: откроется её значение, площадь и население.</li></ol></details>
   <div className="household-workspace"><aside className="stack household-settings">
   <div className="row household-controls"><label>Тип домохозяйства<select value={type} onChange={e=>{setType(e.target.value);setSelected(undefined)}}>{TYPES.map(t=><option key={t[0]} value={t[0]} disabled={!availableTypes.has(t[0])}>{t[1]}{!availableTypes.has(t[0])?' — нет пространственных данных':''}</option>)}</select></label><label>Показатель<select value={mode} onChange={e=>{setMode(e.target.value as any);setSelected(undefined)}}><option value="density">Плотность на км²</option><option value="count">Число в ячейке</option></select></label></div>
   {availableTypes.size<TYPES.length&&<p className="muted">Типы без пространственных данных недоступны. Наличие детей, пары и возраст жителей нельзя определить по одному числу населения.</p>}
   <p className="notice">{official?'Используются значения из источника состава домохозяйств.':'Источник содержит население, но не состав домохозяйств. Значения рассчитаны модельно: средний размер '+fmt(householdSize)+' человека. Это сценарий, а не перепись.'} Год слоя: {q.data?.population?.year??'не указан'}.</p>
   {q.data?.population?.status!=='available'&&<p className="notice">Покрытие неполное{q.data?.population?.summary?.valid_coverage_fraction!=null?' · '+Math.round(q.data.population.summary.valid_coverage_fraction*100)+'% площади':''}. Итог относится к доступной части; пропуски не означают отсутствие домохозяйств.</p>}
   {!rows.length&&<p className="notice">Для выбранного типа нет подтверждённых пространственных данных. Выберите «Все домохозяйства» для сценарной оценки по населению.</p>}
   {householdBasis?.source_url&&<p className="muted">Основа сценария: {householdBasis.territory_name} · перепись {householdBasis.period} · <a href={householdBasis.source_url} target="_blank" rel="noreferrer">официальная таблица</a>.</p>}
   </aside><div className="stack household-visual" ref={mapSection}>
   {rows.length>0&&<HouseholdMap features={features} rows={rows} mode={mode} min={min} max={max} label={label} onSelect={setSelected}/>}
   {selected&&<div className="panel stack"><h3>Ячейка демографического слоя</h3><p><b>{label}</b> · {mode==='density'?fmt(selected.density)+' / км²':fmt(selected.households)+' домохозяйств'}</p><p className="muted">Население: {Number.isFinite(selected.people)?fmt(selected.people):'нет данных'} · площадь валидной части: {Number.isFinite(selected.area)?fmt(selected.area)+' м²':'нет данных'}</p><p className="muted">Источник: {selectedDataset?.source??q.data?.population?.source??'не указан'} · год: {q.data?.population?.year??'не указан'}</p></div>}
   </div></div>
   <div className="grid-two"><div className="panel"><h3>Итог по рабочему слою</h3><div className="metric">{rows.length?fmt(total):'Нет данных'}</div><p className="muted">домохозяйств типа «{label}» · среднее по ячейке {rows.length?fmt(avg):'нет данных'}</p></div><div className="panel"><h3>Качество и ограничения <HelpTip>Покрытие означает долю ячеек, для которых есть валидный растр. NoData не считается нулём.</HelpTip></h3><p className="muted">Ячеек с расчётом: {rows.length} из {features.length}. Состав домохозяйств не содержит персональных данных.</p></div></div>
  </>}
 </div>
}
