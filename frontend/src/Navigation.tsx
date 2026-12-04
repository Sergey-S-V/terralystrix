import {useState} from 'react'
import {sectionPurpose} from './SectionGuide'
const primary=['Карта','Решения и помещения','Сравнение','Отчёт по локации']
const secondary=['Визард','Домохозяйства','Исследование','Данные','Задания','Профили','Настройки']
const label=(name:string)=>name==='Визард'?'С чего начать':name==='Решения и помещения'?'Помещения':name==='Отчёт по локации'?'PDF-отчёт':name
export default function Navigation({tab,onChange}:{tab:string;onChange:(tab:string)=>void}){
 const [open,setOpen]=useState(false)
 const button=(name:string)=><button aria-label={label(name)} aria-current={tab===name?'page':undefined} className={tab===name?'active':''} key={name} title={sectionPurpose(name)} onClick={()=>{onChange(name);setOpen(false)}}><span className="nav-full-label">{label(name)}</span><span className="nav-short-label">{name==='Сравнение'?'Сравнить':name==='Отчёт по локации'?'Отчёт':label(name)}</span></button>
 return <nav className="app-nav" aria-label="Разделы">{primary.map(button)}<div className="secondary-nav"><button aria-expanded={open} aria-controls="more-sections" className={secondary.includes(tab)?'active':''} onClick={()=>setOpen(!open)}>{secondary.includes(tab)?label(tab):'Ещё'} ▾</button>{open&&<div id="more-sections" className="secondary-nav-menu">{secondary.map(button)}</div>}</div></nav>
}
