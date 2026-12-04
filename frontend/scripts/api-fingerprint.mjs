import {createHash} from 'node:crypto'
import {readdirSync,readFileSync} from 'node:fs'
import {join,relative} from 'node:path'
const root=process.argv[2];const files=[]
function visit(path){for(const item of readdirSync(path,{withFileTypes:true})){const child=join(path,item.name);if(item.isDirectory())visit(child);else if(item.name.endsWith('.py')||item.name==='category_registry.json')files.push(child)}}
visit(root);const digest=createHash('sha256')
for(const path of files.sort()){digest.update(relative(root,path).replaceAll('\\','/')+'\0');digest.update(readFileSync(path))}
process.stdout.write(digest.digest('hex'))
