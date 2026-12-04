import {useEffect,useState} from 'react'
import {useQuery} from '@tanstack/react-query'
import {api,post} from './api'
import ErrorFeedback from './ErrorFeedback'
const scenarios=[{id:'slow',title:'С задержкой',color:'#ad7522'},{id:'base',title:'Базовый',color:'#247b83'},{id:'fast',title:'Быстрое заселение',color:'#6570ad'}]
export default function GrowthForecast({projectId,candidateId,projectRevision,candidateRevision}:{projectId:string;candidateId?:string;projectRevision?:number;candidateRevision?:number}){
 const [error,setError]=useState<unknown>()
 const query=useQuery({queryKey:['growth-forecast',projectId,projectRevision,candidateId,candidateRevision],queryFn:()=>api<any>(`/growth-forecast?project_id=${projectId}${candidateId?'&candidate_id='+candidateId:''}`),refetchInterval:30000})
 useEffect(()=>{let alive=true;let timer:ReturnType<typeof setTimeout>;setError(undefined);const prepare=()=>post('/growth-forecast/prepare',{project_id:projectId,candidate_id:candidateId??null}).then(()=>{if(alive){setError(undefined);void query.refetch()}}).catch(e=>{if(alive){setError(e);timer=setTimeout(prepare,30000)}});void prepare();return()=>{alive=false;clearTimeout(timer)}},[projectId,candidateId,projectRevision,candidateRevision])
 const data=query.data,rows:any[]=data?.timeline??[],homes:any[]=data?.eligible_homes??[]
 const maximum=Math.max(1,...rows.flatMap(row=>scenarios.map(s=>row.scenarios[s.id].additional_residents)))
 const x=(i:number)=>40+i*300/Math.max(1,rows.length-1),y=(value:number)=>195-160*value/maximum
 const final=rows[rows.length-1]?.scenarios.base
 return <section className="data-infographic growth-forecast" aria-label="Сценарии роста бизнеса от нового строительства">
  <h4>Как новое жильё может изменить спрос</h4>
  <p className="infographic-note">{data?.scope??'Проверяем рабочую зону'}{data?.location_name?` · ${data.location_name}`:''}</p>
  <p className="infographic-note">Рост продаж условный: доля рынка, конверсия и расходы на жителя считаются неизменными. Заселение происходит постепенно; прибыль из этого расчёта не определяется.</p>
  {(error||query.error)&&<ErrorFeedback error={error??query.error}/>}
  {query.isPending&&<p role="status">Подготавливаем прогноз и проверяем источники строительства…</p>}
  {data&&<>
   {data.reference_cohort&&<p className="notice"><b>Расчёт чувствительности:</b> корпуса пока не подтверждены источниками. Показано, как изменится спрос, если добавятся {data.reference_cohort.flats} квартир со сдачей в {data.reference_cohort.assumed_completion_year} году. Это условный объём, а не найденный дом.</p>}
   {data.modeled_homes>0&&<p className="notice">Для {data.modeled_homes} наблюдаемых жилых строек недостающие параметры рассчитаны моделью. Оценённые квартиры и сроки отмечены ниже.</p>}
   {data.historical_homes>0&&<p className="notice">Для {data.historical_homes} корпусов использованы сохранённые планы: свежую публикацию получить не удалось. Расчёт показывает эффект при выполнении этих планов; их актуальность не подтверждена.</p>}
   <div className="premises-metrics"><article><strong>{homes.length}</strong><span>Учтённых корпусов · {data.modeled_homes??0} с оценёнными параметрами</span></article>
    <article><strong>{(data.reference_cohort?.flats??homes.reduce((sum,row)=>sum+row.planned_flats,0)).toLocaleString('ru-RU')}</strong><span>{data.reference_cohort?'Условный дополнительный объём для сравнения':'Квартир в этих корпусах; оценки отмечены'}</span></article>
    {final&&<article><strong>+{final.additional_residents.toLocaleString('ru-RU')}</strong><span>Дополнительных жителей к {rows[rows.length-1].year} году · базовый сценарий</span></article>}
   </div>
   {rows.length>0?<>
    <svg className="growth-chart" viewBox="0 0 360 240" role="img" aria-label="Сценарный прирост жителей по годам; числовые значения в таблице ниже">
     {[0,.5,1].map(v=><g key={v}><line x1="40" x2="340" y1={y(v*maximum)} y2={y(v*maximum)} stroke="#d5e4e4"/><text x="34" y={y(v*maximum)+4} textAnchor="end">{Math.round(v*maximum).toLocaleString('ru-RU')}</text></g>)}
     {scenarios.map(s=><polyline key={s.id} points={rows.map((row,i)=>`${x(i)},${y(row.scenarios[s.id].additional_residents)}`).join(' ')} fill="none" stroke={s.color} strokeWidth={s.id==='base'?4:2} strokeDasharray={s.id==='base'?undefined:'5 4'}/>)}
     {rows.map((row,i)=><text key={row.year} x={x(i)} y="217" textAnchor="middle">{row.year}</text>)}
     <text x="40" y="20">Дополнительные жители, сценарий</text>
    </svg>
    <div className="quality-summary">{scenarios.map(s=><span key={s.id}><i className="quality-dot" style={{background:s.color}}/>{s.title}</span>)}</div>
    <p className="infographic-note">{data.baseline_normalized?'Нормированная база: 1000 существующих жителей для сравнения сценариев. Это не оценка населения выбранной зоны.':`База сравнения: ${data.baseline_population?.people?.toLocaleString('ru-RU')} жителей по модели ${data.baseline_population?.year}. Это не измеренное население на сегодня.`}</p>
    <div className="overflow"><table><thead><tr><th>Год</th><th>Жители: базовый сценарий</th><th>Диапазон сценариев</th><th>Условный рост продаж</th></tr></thead><tbody>{rows.map(row=><tr key={row.year}><td>{row.year}</td><td>+{row.scenarios.base.additional_residents.toLocaleString('ru-RU')}</td><td>{row.scenarios.slow.additional_residents.toLocaleString('ru-RU')}–{row.scenarios.fast.additional_residents.toLocaleString('ru-RU')}</td><td>{row.scenarios.base.conditional_sales_growth_percent==null?'База населения проверяется':`+${row.scenarios.base.conditional_sales_growth_percent.toLocaleString('ru-RU')}%`}</td></tr>)}</tbody></table></div>
   </>:<p role="status">Автоматический сбор ищет подтверждённые сроки, число квартир и координаты корпусов. Объекты без этих характеристик не получают выдуманный год или прирост продаж.</p>}
   <details className="evidence-details"><summary>Корпуса и сроки сдачи</summary>{homes.map(home=><p key={home.key}><b>{home.name}</b> · {home.planned_flats} квартир {home.flat_count_estimated?'(оценка)':''} · {home.completion_date_estimated?'модельный срок':'заявленная сдача'} {home.commissioning_date}<br/><a href={home.source_url} target="_blank" rel="noreferrer">Источник характеристик</a> · {home.quality_status==='secondary_single_source'?'вторичный источник; срок не подтверждён разрешением на ввод':home.quality_status==='modeled_missing_inputs'?'часть параметров оценена моделью':'характеристики источника'}</p>)}<p>Исключено корпусов с недостаточными или устаревшими характеристиками: {data.excluded_homes?.length??0}. Без пригодной геопривязки: {data.unlocated_homes??0}.</p></details>
   <details className="evidence-details"><summary>Допущения и автоматический поиск данных</summary>
    <p>На квартиру: 2 / 2,5 / 3,2 жителя. Заселение постепенно: 25% / 50% / 75% квартир в год; в сценарии задержки ввод сдвигается на год. Это допущения модели.</p>
    <p>{data.formula}. Доля рынка, конверсия, конкуренция и средние расходы считаются неизменными. Поэтому рост продаж условный; прибыль и вероятность успеха из этих данных не определяются.</p>
    {(data.limitations??[]).map((note:string)=><p key={note}>{note}</p>)}
    {(data.source_checks?.attempts??[]).map((source:any,i:number)=><p key={i}>{source.status==='validated'?'Получены характеристики':'Источник проверен, характеристики не приняты'}: <a href={source.url} target="_blank" rel="noreferrer">публикация</a>{source.reason&&` · ${source.reason}`}</p>)}
   </details>
  </>}
 </section>
}
