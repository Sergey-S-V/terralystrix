import {Category,categoryRegistry} from './categories.generated.ts'
export {Category,categoryRegistry}
export const categoryRows=categoryRegistry.categories as readonly {id:string;label:string;parent:string|null;financial_model?:boolean;color:string}[]
export const categories:Record<string,string>=Object.fromEntries(categoryRows.map(r=>[r.id,r.label]))
export const categoryColors:Record<string,string>=Object.fromEntries(categoryRows.map(r=>[r.id,r.color]))
export const categoryGroups=categoryRows.filter(r=>!r.parent)
export const financialCategories=categoryRows.filter(r=>r.financial_model).map(r=>r.id)
export function categoryRoot(id:string):string{
 let row=categoryRows.find(r=>r.id===id)
 while(row?.parent)row=categoryRows.find(r=>r.id===row!.parent)
 return row?.id??id
}
export function categorySelection(value:unknown):Category[]{
 const values=Array.isArray(value)?value:typeof value==='string'?value.split(','):[]
 return [...new Set(values.filter((v):v is string=>typeof v==='string'&&v in categories))] as Category[]
}
export function restoredCategorySelection(saved:any,projectViewCategory:unknown):Category[]{
 if(Array.isArray(saved?.categoryIds))return categorySelection(saved.categoryIds)
 return categorySelection(saved?.businessCategory||projectViewCategory)
}
export function specificCategoryLabels(ids:string[]):string[]{
 const present=categoryRows.filter(r=>ids.includes(r.id))
 return present.filter(r=>!present.some(other=>other.parent===r.id)).map(r=>r.label)
}
