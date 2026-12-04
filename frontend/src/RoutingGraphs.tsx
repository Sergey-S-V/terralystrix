import {useQuery,useQueryClient} from '@tanstack/react-query'
import {api,post} from './api'
export default function RoutingGraphs({projectId,run}:{projectId:string;run:(action:()=>Promise<unknown>,success?:string)=>Promise<void>}){
 const client=useQueryClient()
 const query=useQuery({queryKey:['routing-graphs',projectId],queryFn:()=>api<any>('/routing/graphs?project_id='+projectId)})
 return <div className="stack"><label>Дорожный граф рабочей зоны<select value={query.data?.selected_graph_id??''} onChange={e=>run(async()=>{await post('/routing/graphs/selection?project_id='+projectId,{graph_id:e.target.value||null});await client.invalidateQueries({queryKey:['routing-graphs',projectId]});await client.invalidateQueries({queryKey:['routing-status',projectId]})},'Выбор дорожного графа сохранён')}><option value="">Автоматически по территории</option>{query.data?.graphs.map((g:any)=><option value={g.id} key={g.id}>{g.name} · {g.covers_project?'зона покрыта':'частичный охват'}</option>)}</select></label>{query.data?.graphs.length===0&&<p className="muted">Сначала подготовьте и подключите граф этого города. Сохранённые радиусы и данные доступны.</p>}</div>
}
