import type {Candidate} from './api'
import {Button} from './components/ui/button'

export type Filters = Record<'poiStatus'|'marked'|'lon'|'lat'|'distance'|'candidateStatus'|'areaMin'|'areaMax'|'rentMin'|'rentMax',string>&{centerMode?:'selected'|'map'}
export const emptyFilters:Filters={poiStatus:'',marked:'',lon:'',lat:'',distance:'',candidateStatus:'',areaMin:'',areaMax:'',rentMin:'',rentMax:'',centerMode:'selected'}
export function monthlyRent(c:Candidate):number|null {
 const p=c.premises
 if(p?.rent_rub==null || !['month','year'].includes(p.rent_period??'') || (p.rent_unit==='per_m2'&&p.area_m2==null))return null
 return p.rent_rub*(p.rent_unit==='per_m2'?p.area_m2!:1)/(p.rent_period==='year'?12:1)
}
export function filterCandidates(items:Candidate[],f:Filters){
 const inRange=(value:number|null|undefined,min:string,max:string)=> (!min&&!max)||value!=null&&(!min||value>=Number(min))&&(!max||value<=Number(max))
 return items.filter(c=>(!f.candidateStatus||c.status===f.candidateStatus)&&inRange(c.premises?.area_m2,f.areaMin,f.areaMax)&&inRange(monthlyRent(c),f.rentMin,f.rentMax))
}
export default function AdvancedFilters({value,onChange,onClear,center,selectedName,onPickCenter,onUseSelectedCenter}:{value:Filters;onChange:(next:Filters)=>void;onClear:()=>void;center?:{name:string};selectedName?:string;onPickCenter:()=>void;onUseSelectedCenter:()=>void}){
 const set=(key:keyof Filters,v:string)=>onChange({...value,[key]:v})
 const input=(key:keyof Filters,label:string,step='any')=><label key={key}>{label}<input type="number" step={step} value={value[key]} onChange={e=>set(key,e.target.value)}/></label>
 return <details><summary>Дополнительные фильтры</summary><div className="stack" style={{marginTop:12}}>
 <label>Статус POI из источника<select value={value.poiStatus} onChange={e=>set('poiStatus',e.target.value)}><option value="">Любой</option><option value="unknown">Не сообщён</option><option value="planned">Планируется</option><option value="active">Действующий</option><option value="closed">Закрытый</option></select></label>
 <label className="row"><input type="checkbox" checked={!!value.marked} onChange={e=>set('marked',e.target.checked?'true':'')}/>POI с моей отметкой</label>
 <p className="muted">Организации рядом · расстояние по прямой, не время пешком.</p>
 <p role="status">Центр: {center?.name??'выберите локацию или точку на карте'}</p>
 <div className="row" style={{flexWrap:'wrap'}}><Button type="button" size="sm" variant="outline" disabled={!selectedName} disabledReason="Сначала выберите сохранённое место в списке локаций." onClick={onUseSelectedCenter}>От выбранной локации</Button><Button type="button" size="sm" variant="outline" onClick={onPickCenter}>Выбрать центр на карте</Button></div>
 <label>Максимальное расстояние, м<input type="number" min="10" max="20000" value={value.distance} disabled={!center} placeholder="Без ограничения" onChange={e=>set('distance',e.target.value)}/></label>
 {!center&&<p className="muted">Фильтр расстояния не применяется, пока не выбран центр.</p>}
 <div className="row" style={{flexWrap:'wrap'}}>{[500,1000,2000].map(m=><Button type="button" key={m} size="sm" variant="outline" disabled={!center} disabledReason="Выберите центр расстояния." onClick={()=>set('distance',String(m))}>{m<1000?`${m} м`:`${m/1000} км`}</Button>)}<Button type="button" size="sm" variant="ghost" onClick={()=>set('distance','')}>Без ограничения</Button></div>
 <label>Решение по локации<select value={value.candidateStatus} onChange={e=>set('candidateStatus',e.target.value)}><option value="">Любое</option>{Object.entries({new:'Новый',review:'На проверке',selected:'Выбран',deferred:'Отложен',rejected:'Отклонён'}).map(([id,label])=><option key={id} value={id}>{label}</option>)}</select></label>
 {input('areaMin','Площадь от, м²')}{input('areaMax','Площадь до, м²')}{input('rentMin','Полная аренда от, ₽/месяц')}{input('rentMax','Полная аренда до, ₽/месяц')}
 <p className="muted">Ставка за м² умножается на площадь; годовая делится на 12. При неизвестной площади или ставке объект не проходит числовой фильтр.</p>
 <button type="button" onClick={onClear}>Очистить фильтры</button>
 </div></details>
}
