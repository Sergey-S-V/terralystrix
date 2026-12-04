import type { components } from './api-schema'
import {validateResponse} from './contracts'
export type Project=components['schemas']['ProjectOut']
export type Candidate=components['schemas']['CandidateOut']
export type CandidateInput=components['schemas']['CandidateIn']
export type Job=components['schemas']['JobOut']
export type CollectionInput=components['schemas']['CollectionIn']
export type AnalysisInput=components['schemas']['AnalysisIn']
export type ImportInput=components['schemas']['ImportConfirm']
export async function api<T>(path:string,options?:RequestInit):Promise<T>{
 let response:Response
 try{response=await fetch('/api'+path,{...options,headers:{...(options?.body instanceof FormData?{}:{'Content-Type':'application/json'}),...options?.headers}})}catch(error){if(error instanceof Error&&error.name==='AbortError')throw error;throw new Error('Нет соединения с приложением. Проверьте запуск Bestplaces и подключение к localhost.')}
 if(!response.ok){let detail;try{detail=(await response.json()).detail}catch{detail=response.statusText};const message=typeof detail==='string'?detail:Array.isArray(detail)?detail.map(validationMessage).join(' '):'Не удалось выполнить запрос';throw new Error(`HTTP ${response.status}: ${message}`)}
 let value:unknown
 try{value=await response.json()}catch{throw new Error('Сервер вернул неожиданный ответ вместо данных. Обновите страницу после завершения запуска приложения.')}
 if((options?.method??'GET').toUpperCase()==='GET')validateResponse(path,value)
 return value as T
}
function validationMessage(error:any):string{
 const labels:Record<string,string>={factor_id:'Фактор',weight:'Вес',direction:'Направление',min_value:'Нижний порог',max_value:'Верхний порог',name:'Название',configuration:'Конфигурация',factors:'Факторы',source_ids:'Начальные точки',target_ids:'Конечные точки',lon:'Долгота',lat:'Широта',radius_m:'Радиус',minutes:'Время зоны',population_dataset_id:'Слой населения'}
 const field=error.loc?.at(-1),label=labels[field]??'Поле ввода'
 if(error.type==='literal_error'&&field==='factor_id')return 'Неизвестный фактор профиля. Выберите фактор из списка.'
 if(error.type==='missing')return `Заполните обязательное поле: ${label}.`
 if(error.type==='value_error')return String(error.msg).replace(/^Value error, /,'')
 if(error.type==='extra_forbidden')return 'В конфигурации есть неизвестное поле.'
 if(['too_long','too_short','string_too_long','string_too_short'].includes(error.type))return `${label}: проверьте длину или количество элементов.`
 return `${label}: значение не соответствует допустимому формату или границам.`
}
export const post=<T>(path:string,body:unknown)=>api<T>(path,{method:'POST',body:JSON.stringify(body)})
export const put=<T>(path:string,body:unknown)=>api<T>(path,{method:'PUT',body:JSON.stringify(body)})
export const key=()=>crypto.randomUUID()
export const PILOT={type:'Polygon',coordinates:[[[37.6,55.76],[37.625,55.76],[37.625,55.78],[37.6,55.78],[37.6,55.76]]]}
export {categories} from './categories'
