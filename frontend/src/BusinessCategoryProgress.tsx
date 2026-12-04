import {useState} from 'react'
import {categoryRows} from './categories'

const phases:Record<string,string>={queued:'В очереди',collecting_parameters:'Проверяются публичные цены',parameters_ready:'Параметры подготовлены',running:'Расчёт зон',completed:'Расчёт завершён'}
export default function BusinessCategoryProgress({payload,category}:{payload:any;category:string}){
 const [search,setSearch]=useState('')
 const states=payload?.job?.counts?.category_states??payload?.result?.category_summary??{}
 const completed=Object.values(states).filter((r:any)=>r.state==='completed').length
 const row=(key:string)=>{
  const r=states[key];if(!r)return <span>Ожидает автоматической подготовки</span>
  return <><span>{phases[r.state]??r.state} · {r.cells_done??0} / {r.cells_total??'…'} зон</span>
   {r.cells_total>0&&<progress aria-label={'Расчёт категории '+(r.label??key)} value={r.cells_done??0} max={r.cells_total}/>}
   <small className="muted">{r.parameters==='public_price_proxy'?`Публичные цены · ${r.source_count??'несколько'} источников`:'Цена и часть параметров — сценарные допущения'}{r.state==='completed'?` · денежная оценка в ${r.money_cells??0} зонах`:''}</small>
   {r.reason&&<small className="muted">{r.reason}</small>}</>
 }
 return <section className="business-evidence-note stack" aria-label="Прогресс расчёта категорий">
  <b>Автоматический расчёт · {completed} / {categoryRows.length} категорий завершено</b>
  <div className="stack"><b>{categoryRows.find(r=>r.id===category)?.label}</b>{row(category)}</div>
  <details><summary>Прогресс по каждой категории</summary><div className="stack">
   <label>Найти категорию<input value={search} onChange={e=>setSearch(e.target.value)} placeholder="Например, пекарни"/></label>
   <div className="stack" style={{maxHeight:360,overflowY:'auto'}}>{categoryRows.filter(r=>r.label.toLocaleLowerCase('ru').includes(search.toLocaleLowerCase('ru'))).map(r=><article className="stack" key={r.id}><b>{r.label}</b>{row(r.id)}</article>)}</div>
  </div></details>
 </section>
}
