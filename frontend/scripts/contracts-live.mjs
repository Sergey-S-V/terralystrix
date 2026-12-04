import {validateResponse} from '../src/contracts.ts'
const base=process.env.BESTPLACES_TEST_URL??'http://localhost:8080/api'
async function check(path){const response=await fetch(base+path);if(!response.ok)throw Error(`${path}: HTTP ${response.status}`);const value=await response.json();validateResponse(path,value);return value}
const projects=await check('/projects');await check('/settings')
for(const p of projects.slice(0,1)){
 for(const path of [`/projects/${p.id}/candidates`,`/analyses?project_id=${p.id}`,`/mvp/catalogue?project_id=${p.id}`,`/mvp/offers?project_id=${p.id}`,`/mvp/overlays?project_id=${p.id}`,`/demography/sources?project_id=${p.id}`,`/automatic-data/status?project_id=${p.id}`,`/location-reports?project_id=${p.id}`]){await check(path);console.log('PASS',path.split('?')[0])}
}
