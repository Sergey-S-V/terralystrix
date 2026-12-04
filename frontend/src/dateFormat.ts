import {useQuery} from '@tanstack/react-query'
import {api} from './api'
export function useDateFormat(){
 const {data}=useQuery({queryKey:['settings'],queryFn:()=>api<any>('/settings')})
 let timeZone=data?.config?.timezone??Intl.DateTimeFormat().resolvedOptions().timeZone
 try{new Intl.DateTimeFormat('ru-RU',{timeZone})}catch{timeZone='Europe/Moscow'}
 return (value:string)=>Number.isNaN(Date.parse(value))?'Дата не указана':new Date(value).toLocaleString('ru-RU',{timeZone})+' · '+timeZone
}
