import {useEffect} from 'react'
import {useQuery} from '@tanstack/react-query'
import {api} from './api'
export default function PopulationControl({value,onChange,projectId}:{value:string;onChange:(value:string)=>void;projectId:string}){
 const layers=useQuery({queryKey:['population-datasets',projectId],queryFn:()=>api<any[]>('/population/datasets?project_id='+projectId),staleTime:10000,refetchInterval:30000})
 const selected=layers.data?.find(d=>d.id===value)
 // The project preparation controller selects and verifies the layer automatically.
 useEffect(()=>{if(value&&layers.data&&!selected)onChange('')},[value,layers.data])
 return <div className="stack"><b>Население · автоматический выбор</b><p className="muted">{selected?`${selected.source} · ${selected.year} год`:'Проверяется подходящий слой рабочей зоны…'}</p><p className="muted">Модель по году слоя. Частичные пиксели распределяются равномерно; участки без данных не считаются нулевым населением.</p>{layers.error&&<p className="error">Не удалось прочитать список растров; сохранённый выбор проверяется автоматически.</p>}</div>
}
