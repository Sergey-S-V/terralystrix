/** A measured zero is valid; null, booleans and NoData are never zero. */
export function validCount(value:unknown):number {
 return typeof value==='number'&&Number.isFinite(value)&&value>=0?value:NaN
}

function firstPresent(properties:Record<string,unknown>,keys:string[]):unknown {
 for(const key of keys)if(Object.prototype.hasOwnProperty.call(properties,key))return properties[key]
 return undefined
}

export function householdRows(features:any[],key:string,householdSize:number) {
 return features.flatMap((f:any,i:number)=>{
  const p=f.properties??{},directKeys=['households_'+key,key+'_households']
  const hasDirect=directKeys.some(k=>Object.prototype.hasOwnProperty.call(p,k))
  const direct=validCount(firstPresent(p,directKeys))
  const people=validCount(firstPresent(p,['people','population','residents']))
  const area=validCount(firstPresent(p,['valid_area_m2','area_m2']))
  const households=hasDirect?direct:key==='total'&&Number.isFinite(people)&&Number.isFinite(householdSize)&&householdSize>0?people/householdSize:NaN
  if(!Number.isFinite(households)||!Number.isFinite(area)||area<=0)return []
  const density=households/(area/1e6)
  if(!Number.isFinite(density))return []
  return [{f,i,people,households,area,density,method:hasDirect?'source':'model'}]
 })
}

export function usableHouseholdPopulation(population:any):boolean {
 return ['available','partial','incomplete'].includes(population?.status)&&Array.isArray(population?.features)
  &&householdRows(population.features,'total',2.5).length>0
}
