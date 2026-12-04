type RecordValue=Record<string,unknown>
const object=(v:unknown):v is RecordValue=>!!v&&typeof v==='object'&&!Array.isArray(v)
const array=(v:unknown):v is unknown[]=>Array.isArray(v)
const text=(v:unknown)=>typeof v==='string'
const number=(v:unknown)=>typeof v==='number'&&Number.isFinite(v)
function collection(v:unknown){return object(v)&&v.type==='FeatureCollection'&&array(v.features)&&v.features.every(f=>object(f)&&object(f.properties)&&object(f.geometry))}
/** Reject incompatible API payloads at the boundary rather than during rendering. */
export function validateResponse(path:string,value:unknown):void{
 const route=path.split('?')[0];let valid=true
 if(route==='/projects')valid=array(value)&&value.every(p=>object(p)&&text(p.id)&&text(p.name)&&text(p.city)&&number(p.analysis_crs)&&object(p.territory))
 else if(route==='/settings')valid=object(value)&&object(value.config)&&text(value.config.timezone)
 else if(/^\/projects\/[^/]+\/candidates$/.test(route))valid=array(value)&&value.every(p=>object(p)&&text(p.id)&&text(p.name)&&number(p.lon)&&number(p.lat))
 else if(route==='/analyses')valid=array(value)&&value.every(p=>object(p)&&text(p.id)&&text(p.created_at)&&object(p.manifest)&&object(p.result)&&array(p.result.candidates)&&p.result.candidates.every(r=>object(r)&&object(r.candidate)&&text(r.candidate.id)&&object(r.quality)&&object(r.zone)))
 else if(route==='/mvp/catalogue')valid=collection(value)&&object(value)&&object(value.totals)&&object(value.quality)&&array(value.quality.datasets)
 else if(route==='/mvp/offers')valid=object(value)&&array(value.offers)&&value.offers.every(o=>object(o)&&text(o.offer_key)&&number(o.area_m2)&&number(o.lon)&&number(o.lat))&&collection(value.grid)
 else if(route==='/mvp/overlays')valid=object(value)&&object(value.population)&&array(value.population.features)&&object(value.potential)&&array(value.potential.features)
 else if(route==='/demography/sources')valid=object(value)&&array(value.sources)&&value.sources.every(s=>object(s)&&text(s.id)&&array(s.rows)&&array(s.household_rows))
 else if(route==='/automatic-data/status')valid=object(value)&&text(value.project_id)
 else if(route==='/collection-progress')valid=object(value)&&array(value.sources)&&object(value.services)&&object(value.services.worker)&&object(value.services.browser)
 else if(route==='/location-reports')valid=array(value)&&value.every(r=>object(r)&&text(r.id)&&object(r.files))
 else if(route.startsWith('/location-reports/preparations/'))valid=object(value)&&text(value.id)&&text(value.state)&&object(value.result)
 if(!valid)throw new Error(`Ответ сервера не соответствует формату раздела ${route}. Обновите приложение; сохранённые данные не изменены.`)
}
