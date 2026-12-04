import {useId,useState} from 'react'
import {categories,categoryRows,categoryGroups,categoryRoot,financialCategories,categoryColors} from './categories'

export function CategoryOptions({economics=false}:{economics?:boolean}){
 return <>{categoryGroups.map(group=><optgroup key={group.id} label={group.label}>{categoryRows.filter(r=>categoryRoot(r.id)===group.id).map(row=><option key={row.id} value={row.id}>{row.label}{economics&&!financialCategories.includes(row.id)?' · анализ окружения':''}</option>)}</optgroup>)}</>
}

export default function CategoryPicker({value,onChange,counts,label='Категории',emptyLabel='Все категории'}:{value:string[];onChange:(v:string[])=>void;counts?:Record<string,number>;label?:string;emptyLabel?:string}){
 const [search,setSearch]=useState('');const id=useId()
 const parents=(key:string)=>{const result:string[]=[];let row=categoryRows.find(r=>r.id===key);while(row?.parent){result.push(row.parent);row=categoryRows.find(r=>r.id===row!.parent)}return result}
 const toggle=(key:string)=>onChange(value.includes(key)?value.filter(v=>v!==key):[...value.filter(v=>!parents(v).includes(key)),key])
 const matches=(row:typeof categoryRows[number])=>(row.label+' '+categories[categoryRoot(row.id)]).toLocaleLowerCase('ru').includes(search.trim().toLocaleLowerCase('ru'))
 return <section className="category-picker" aria-label={label}>
  <div className="category-selected" aria-live="polite">{value.length?value.map(key=><button type="button" className="category-chip" key={key} aria-label={'Убрать категорию '+categories[key]} onClick={()=>onChange(value.filter(v=>v!==key))}><span aria-hidden="true" style={{color:categoryColors[key]}}>● </span>{categories[key]}{counts?' · '+(counts[key]??0):''} ×</button>):<span className="muted">{emptyLabel}</span>}</div>
  <details><summary>{label} · {value.length?'выбрано '+value.length:'все'} · справочник {categoryRows.length}</summary>
   <div className="stack"><label htmlFor={id}>Найти категорию</label><input id={id} value={search} onChange={e=>setSearch(e.target.value)} placeholder="Например, пекарни или автомойки"/>
    <button type="button" className="category-reset" disabled={!value.length} onClick={()=>onChange([])}>Показать все категории</button>
    <div className="category-tree">{categoryGroups.map(group=>{
     const rows=categoryRows.filter(r=>categoryRoot(r.id)===group.id&&matches(r));if(!rows.length)return null
     return <details key={group.id} open={search.trim()?true:undefined}><summary>{group.label}{counts?' · '+(counts[group.id]??0):''}</summary><div className="stack">{rows.map(row=>{const inherited=parents(row.id).some(p=>value.includes(p));return <label className="category-choice" key={row.id} title={inherited?'Выбран весь раздел; снимите его галочку, чтобы выбирать подкатегории.':undefined}><input type="checkbox" aria-label={row.label} checked={value.includes(row.id)||inherited} disabled={inherited} onChange={()=>toggle(row.id)}/><span>{row.id===group.id?'Весь раздел':row.label}</span>{counts&&<span className="muted">{counts[row.id]??0}</span>}</label>})}</div></details>
    })}</div>
    {!categoryRows.some(matches)&&<p className="muted">Категория не найдена. Попробуйте другое название.</p>}
    <p className="muted">Можно выбрать несколько категорий. Объект из нескольких категорий показывается одной точкой; счётчики категорий могут пересекаться.</p>
   </div>
  </details>
 </section>
}
