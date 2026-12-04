export function zoneMatchesParameters(saved:any,current:any){
 if(!saved)return false
 for(const field of ['mode','radius_m','minutes','walking_speed_kmh','population_dataset_id','profile_version_id','business_category','as_of'])if((saved[field]??null)!==(current[field]??null))return false
 for(const field of ['brands','categories','source_ids'])if(JSON.stringify([...(saved[field]??[])].sort())!==JSON.stringify([...(current[field]??[])].sort()))return false
 return JSON.stringify(saved.polygon??null)===JSON.stringify(current.polygon??null)
}
