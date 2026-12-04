import {categories as business} from './categories'
export function analysisLabel(a:any,formatDate:(v:string)=>string){
 const p=a.manifest?.parameters??{},names=(a.result?.candidates??[]).map((r:any)=>r.candidate?.name??'Локация').join(', ')
 const zone=p.polygon?'контур':p.mode==='pedestrian'?`пешком ${p.minutes} мин`:p.mode==='auto'?`автомобиль ${p.minutes} мин`:`радиус ${p.radius_m??'—'} м`
 return `${names||'Расчёт'} · ${zone} · ${p.business_category?business[p.business_category]??p.business_category:(p.categories?.length?p.categories.map((c:string)=>business[c]??c).join(', '):'все категории')} · ${formatDate(a.created_at)} · ${a.id.slice(0,6)}`
}
