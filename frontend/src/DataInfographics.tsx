import {mapScales,type MapScale} from './mapScales'
type Layer = {status?:string;state?:string;year?:number;records?:number;offers?:number;result?:{offers?:number};attempts?:Layer[]}
export function MapLegend({enabled,populationYear}:{enabled:Record<string,boolean>;populationYear?:number}){
 const active=(Object.keys(mapScales) as MapScale[]).filter(key=>enabled[key])
 if(!active.length)return null
 return <section className="data-infographic" aria-label="Легенда цветовых слоёв карты"><h4>Как читать цвета карты</h4>
  {active.map(key=>{const scale=mapScales[key];return <article className="map-scale-card" key={key}>
   <b>{scale.title}{key==='population'&&populationYear?` · модель ${populationYear}`:''}</b><span className="price-unit">{scale.unit}</span>
   <div className="map-scale-gradient" style={{background:`linear-gradient(to right,${scale.colors.map((color,i)=>`${color} ${100*scale.values[i]/scale.values[scale.values.length-1]}%`).join(',')})`}} aria-hidden="true"/>
   <div className="map-scale-values">{scale.values.map((value,i)=><span key={value} style={{left:`${100*value/scale.values[scale.values.length-1]}%`,transform:i===0?'none':i===scale.values.length-1?'translateX(-100%)':'translateX(-50%)'}}>{value.toLocaleString('ru-RU')}{i===scale.values.length-1&&key!=='potential'?' и выше':''}</span>)}</div>
   <p className="infographic-note">{scale.note}</p>
   {(key==='rent'||key==='sale')&&<p className="infographic-note"><i className="legend-missing"/> Серый: медиана не рассчитана из-за малой выборки. Пустой участок: нет показанной ячейки.</p>}
  </article>})}
  {active.length>1&&<p className="infographic-note">Несколько цветовых слоёв накладываются друг на друга. Для сравнения значений включайте их по одному; точное число видно при нажатии на ячейку.</p>}
 </section>
}
export function PickupInfographic({counts,onSelect}:{counts:Record<string,number>;onSelect:(brand:string)=>void}){
 const rows=[['ozon','Ozon'],['wildberries','Wildberries'],['yandex','Яндекс']].map(([id,title])=>({id,title,count:Number.isFinite(counts[id])?Math.max(0,counts[id]):0}))
 const maximum=Math.max(1,...rows.map(row=>row.count))
 return <section className="data-infographic" aria-label="Конкуренты ПВЗ по брендам"><h4>Пункты выдачи в рабочей зоне</h4>
  <div className="category-bars">{rows.map(row=><button type="button" className="pickup-bar" key={row.id} onClick={()=>onSelect(row.id)} aria-label={`Показать ПВЗ ${row.title}: ${row.count}`}>
   <span>{row.title}</span><span className="category-bar-track" aria-hidden="true"><i style={{width:`${100*row.count/maximum}%`}}/></span><b>{row.count.toLocaleString('ru-RU')}</b>
  </button>)}</div>
  <p className="infographic-note">Нажмите на бренд, чтобы показать его ПВЗ на карте. Это объекты доступного каталога по всей зоне, не доли рынка и не число конкурентов в пешем радиусе. Постаматы считаются отдельно.</p>
 </section>
}
import {preparationNames as layerNames} from './preparationLabels'
function describe(row:Layer):{tone:string;label:string}{
 const state=row.status??row.state??''
 if(state==='scenario')return {tone:'history',label:'Сценарий вычислен; входы проверяются отдельно'}
 if(state==='not_applicable')return {tone:'pending',label:'Появится после выбора места'}
 if(state==='no_public_provider')return {tone:'gap',label:'Нет проверенного поставщика'}
 if(state==='waiting_dependency')return {tone:'pending',label:'Ждёт исходных слоёв'}
 if(state.startsWith('historical'))return {tone:'history',label:'Исторические данные'}
 if(['unavailable','unsupported_scope','failed','rejected'].includes(state))return {tone:'gap',label:'Нужно дополнить'}
 if(['queued','running','checking','waiting_retry','plan_preserved'].includes(state))return {tone:'pending',label:'Сбор или проверка'}
 if(state==='partial'||row.attempts?.some(a=>['failed','unavailable','partial'].includes(a.status??a.state??'')))return {tone:'history',label:'Частичный результат'}
 if(['available','fresh_cached','completed','checked','calendar_valid_cached','empty_observed'].includes(state))return {tone:'ready',label:state==='empty_observed'?'Объектов не найдено':'Проверка пройдена'}
 return {tone:'pending',label:'Статус уточняется'}
}
export function LayerInfographic({layers,progress}:{layers:Record<string,Layer>;progress?:number}){
 const rows=Object.keys(layerNames).map(id=>{const row=layers[id]??{};return {id,row,...describe(row)}})
 const counts=(tone:string)=>rows.filter(row=>row.tone===tone).length
 const steps=Math.max(0,Math.min(100,Number(progress)||0))
 return <section className="data-infographic" aria-label="Состояние данных по слоям">
  <div className="infographic-heading"><h4>Что уже собрано</h4><span>Этапы подготовки: {steps}%</span></div>
  <progress className="data-progress" value={steps} max={100} aria-label="Выполнение этапов подготовки"/>
  <div className="quality-summary">{[['ready','Проверены'],['history','Исторические / частичные'],['pending','В процессе'],['gap','Нужно дополнить']].map(([tone,label])=><span key={tone}><i className={`quality-dot ${tone}`}/>{label}: <b>{counts(tone)}</b></span>)}</div>
  <div className="layer-card-grid">{rows.map(({id,row,tone,label})=><article className={`layer-card ${tone}`} key={id}>
   <b>{layerNames[id]??id}</b><span className="layer-status"><i className={`quality-dot ${tone}`}/>{label}</span>
   {row.year!=null&&<strong>{row.year}<small>год исходной модели</small></strong>}
   {row.records!=null&&<strong>{row.records.toLocaleString('ru-RU')}<small>записей</small></strong>}
  </article>)}</div>
  <p className="infographic-note">Процент показывает выполнение этапов, а не точность или полноту данных. Исторические значения сохраняют исходный год. Измеренный поток и расчётный потенциал — разные показатели.</p>
 </section>
}
import {categories as categoryNames} from './categories'
export function PremisesInfographic({data}:{data:any}){
 const count=(value:unknown)=>typeof value==='number'&&Number.isFinite(value)&&value>=0?value:0
 const rows:any[]=Array.isArray(data.offers)?data.offers:[]
 const cells:any[]=Array.isArray(data.grid_summary)?data.grid_summary:[]
 const metrics=[['Показано с фильтрами',count(data.count)],['Доступно в зоне до фильтров',count(data.connected_count)],['Не обработано или без координат',count(data.unresolved_count)],['Источников с привязанными объектами',count(data.source_count)]] as const
 return <section className="data-infographic" aria-label="Качество объявлений и выборки цен">
  <h4>Помещения: что видно на карте</h4>
  <div className="premises-metrics">{metrics.map(([label,value])=><article key={label}><strong>{value.toLocaleString('ru-RU')}</strong><span>{label}</span></article>)}</div>
  <div className="price-evidence-grid">{[['rent','Аренда','₽/м² в месяц'],['sale','Продажа','₽/м²']].map(([deal,title,unit])=>{
   const offers=rows.filter(r=>r.deal_type===deal)
   const quoted=offers.filter(r=>Number.isFinite(r[deal==='rent'?'price_m2_month':'price_m2']))
   const grid=cells.filter(r=>r.deal_type===deal)
   const supported=grid.filter(r=>count(r.sample_count)>=3&&r.median_rub_m2!=null).length
   return <article key={deal}><b>{title}</b><span className="price-unit">{unit}</span>
    <div className="evidence-number">{quoted.length}<small>из {offers.length} объявлений с сопоставимой ценой</small></div>
    <div className="evidence-bar" aria-hidden="true"><i style={{width:`${offers.length?100*quoted.length/offers.length:0}%`}}/></div>
    <p>{supported} ячеек с медианой по ≥3 объявлениям<br/>{grid.length-supported} ячеек с меньшей выборкой или без медианы</p>
   </article>
  })}</div>
  <details className="evidence-details"><summary>Почему часть объявлений не показывается</summary>
   <p>Снято с публикации по сообщению источника: <b>{count(data.excluded_unavailable_count)}</b>. Устарело или нет даты: <b>{count(data.excluded_stale_count)}</b>.</p>
   <p>Причины могут пересекаться — их нельзя складывать как независимые группы. Записи без пригодных координат не участвуют в локальной карте. При неизвестном периоде аренды месячная цена не рассчитывается.</p>
  </details>
  <p className="infographic-note">Показатели цен учитывают текущие фильтры; причины исключения относятся к данным до фильтров. Три объявления — минимальная выборка, а не гарантия точности. Цена предложения не подтверждает цену сделки и доступность помещения.</p>
 </section>
}
export function CategoryInfographic({counts,incomplete=false}:{counts:Record<string,number>;incomplete?:boolean}){
 const rows=Object.entries(counts).filter(([,count])=>Number.isFinite(count)&&count>0).sort((a,b)=>b[1]-a[1])
 const maximum=Math.max(1,...rows.map(([,count])=>count))
 if(!rows.length)return null
 return <section className="data-infographic" aria-label="Количество объектов по категориям">
  <h4>Каких объектов больше в рабочей зоне</h4>
  {incomplete&&<p className="infographic-note">Загрузка каталога ограничена: сравнение предварительное, часть записей не вошла в расчёт.</p>}
  <div className="category-bars">{rows.map(([id,count])=><div className="category-bar-row" key={id}>
   <span>{categoryNames[id]??id}</span><div className="category-bar-track" aria-hidden="true"><i style={{width:`${100*count/maximum}%`}}/></div><b>{count.toLocaleString('ru-RU')}</b>
  </div>)}</div>
  <p className="infographic-note">Число объектов в доступном каталоге, не доля рынка. Длина полосы сравнивается с самой многочисленной категорией; один объект может иметь несколько категорий.</p>
 </section>
}
