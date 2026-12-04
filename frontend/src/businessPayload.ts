/** Decode shared evidence once, retaining object identity across categories. */
export function expandBusinessResult(result:any):any{
 if(result==null||result.encoding==null)return result
 if(result.encoding!=='business-shared-values/1'||!Array.isArray(result.shared_values)||!Array.isArray(result.cells))throw new Error('Формат экономической карты изменился. Обновите приложение.')
 const {encoding,shared_values,cells,...metadata}=result
 return {...metadata,cells:cells.map((cell:any)=>({...cell,categories:Object.fromEntries(Object.entries(cell.categories).map(([key,raw]:any)=>{
  const {shared_refs,...row}=raw
  for(const [field,index] of Object.entries(shared_refs)){
   if(typeof index!=='number'||!Number.isInteger(index)||index<0||index>=shared_values.length)throw new Error('Повреждены общие данные экономической карты. Запустите обновление расчёта.')
   row[field]=shared_values[index]
  }
  return [key,row]
 }))}))}
}
