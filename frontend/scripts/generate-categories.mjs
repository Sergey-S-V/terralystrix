import fs from 'node:fs'
import path from 'node:path'
import {fileURLToPath} from 'node:url'
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..')
const source=process.env.BESTPLACES_CATEGORY_SOURCE??path.resolve(root,'../backend/app/category_registry.json')
const registry=JSON.parse(fs.readFileSync(source,'utf8'))
const ids=registry.categories.map(r=>r.id)
if(new Set(ids).size!==ids.length)throw new Error('Duplicate category IDs')
for(const row of registry.categories)if(row.parent&&!ids.includes(row.parent))throw new Error('Unknown category parent')
const code='// Generated from backend/app/category_registry.json; edit that file only.\n'+
 'export enum Category {\n'+ids.map(id=>`  ${id.toUpperCase()} = ${JSON.stringify(id)},`).join('\n')+'\n}\n'+
 'export const categoryRegistry = '+JSON.stringify(registry,null,2)+' as const\n'
const target=path.join(root,'src/categories.generated.ts')
if(process.argv.includes('--check')){if(fs.readFileSync(target,'utf8')!==code)throw new Error('Category registry is out of sync')}else fs.writeFileSync(target,code)
