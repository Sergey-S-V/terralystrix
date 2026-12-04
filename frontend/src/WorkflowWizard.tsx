import {useEffect,useState} from 'react'
import {ArrowLeft,ArrowRight,CheckCircle2} from 'lucide-react'
import {Button} from './components/ui/button'
import HelpTip from './HelpTip'

type Props={project:any; candidates:any[]; selectedId:string; selectedIds:string[]; analysis:any; onNavigate:(tab:string)=>void; onSelect:(id:string)=>void}
const steps=[['point','Точка и зона','Выберите место, радиус или полигон рабочей зоны.'],['sources','Данные','Источники организаций, помещений и демографии проверяются автоматически.'],['analysis','Расчёт','Запустите анализ конкурентов, населения и пешей доступности.'],['result','Результат','Откройте карты, графики, стоимость и риски.']]
export default function WorkflowWizard({project,candidates,selectedId,selectedIds,analysis,onNavigate,onSelect}:Props){
 const readStep=()=>{const value=Number(localStorage.getItem('bestplaces-wizard-'+project.id)??0);return Number.isInteger(value)&&value>=0&&value<steps.length?value:0}
 const [step,setStep]=useState(readStep); const current=steps[step]
 useEffect(()=>{setStep(readStep())},[project.id])
 useEffect(()=>{localStorage.setItem('bestplaces-wizard-'+project.id,String(step))},[step,project.id])
 const hasPoint=candidates.some(c=>c.id===selectedId)||selectedIds.some(id=>candidates.some(c=>c.id===id))
 const hasResult=!!analysis?.result?.candidates?.some((r:any)=>r.candidate.id===selectedId||selectedIds.includes(r.candidate.id))
 const completed=[hasPoint,false,hasResult,hasResult]
 const go=(tab:string)=>onNavigate(tab)
 return <div className="page stack wizard">
  <div className="field-head"><div><h2>Пошаговый анализ локации <HelpTip>Визард ведёт от выбора точки до итоговой оценки. На каждом шаге сохраняется общий контекст проекта, поэтому можно вернуться назад и уточнить параметры.</HelpTip></h2><p className="muted">{project.city} · рабочая зона «{project.name}»</p></div></div>
  <div className="wizard-steps">{steps.map((s,i)=><button key={s[0]} aria-current={i===step?'step':undefined} className={i===step?'wizard-step active':completed[i]?'wizard-step done':'wizard-step'} onClick={()=>setStep(i)}><span>{completed[i]?<CheckCircle2 size={16}/>:i+1}</span>{s[1]}</button>)}</div>
  <section className="panel stack"><h3>{current[1]} <HelpTip>{current[2]}</HelpTip></h3>
   {step===0&&<><p>Сначала создайте или выберите локацию. Точка сохраняется кликом по карте без заполнения карточки. Радиус показывает близкое окружение по прямой, а пешеходная зона строится по дорожному графу.</p><div className="row"><Button onClick={()=>go('Карта')}>Открыть карту</Button>{candidates.length>0&&<label>Выбрать точку<select value={selectedId} onChange={e=>onSelect(e.target.value)}><option value="">— выберите локацию —</option>{candidates.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>}</div></>}
   {step===1&&<><p>Проверьте свежесть и покрытие данных. Организации нужны для конкуренции, объявления — для оценки помещения, население — для контекста спроса.</p><div className="row"><Button onClick={()=>go('Данные')}>Открыть данные и источники</Button><Button variant="outline" onClick={()=>go('Карта')}>Настроить слои на карте</Button></div></>}
   {step===2&&<><p>Выберите одну или несколько локаций, задайте радиус или время пешком и запустите расчёт. Результаты считаются отдельно для каждой точки.</p><p className="muted">Выбрано для сравнения: {selectedIds.length|| (selectedId?1:0)}. Последний расчёт: {analysis?'есть':'ещё нет'}.</p><div className="row"><Button onClick={()=>{go('Карта')}}>Настроить и запустить расчёт</Button><Button variant="outline" onClick={()=>go('Сравнение')}>Открыть матрицу маршрутов</Button></div></>}
   {step===3&&<><p>Итоговая страница содержит карту зоны, конкурентов, модельное население, пешеходную доступность, помещения, стоимость, графики и ограничения качества данных.</p><div className="row"><Button onClick={()=>go('Сравнение')}>Открыть итоговый анализ</Button><Button variant="outline" onClick={()=>go('Решения и помещения')}>Открыть помещения и решения</Button><Button variant="outline" onClick={()=>go('Исследование')}>Открыть графики и спрос</Button></div>{!analysis&&<p className="notice">Сначала выполните расчёт на шаге «Расчёт», чтобы итоговые показатели появились.</p>}</>}
  </section>
  <div className="row" style={{justifyContent:'space-between'}}><Button variant="ghost" disabledReason={'Это первый шаг. Начните с выбора точки или перейдите к следующему шагу.'} disabled={step===0} onClick={()=>setStep(step-1)}><ArrowLeft size={15}/>Назад</Button>{step<steps.length-1&&<Button disabled={step===0&&!hasPoint||step===2&&!hasResult} disabledReason={step===0?'Выберите сохранённую локацию или добавьте её на карте.':'Для выбранной локации ещё нет результата. Запустите расчёт на карте.'} onClick={()=>setStep(step+1)}>Далее<ArrowRight size={15}/></Button>}</div>
 </div>
}
