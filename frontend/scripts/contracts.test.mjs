import test from 'node:test'
import assert from 'node:assert/strict'
import {validateResponse} from '../src/contracts.ts'
test('reject incompatible settings and missing candidate properties',()=>{
 assert.throws(()=>validateResponse('/settings',[]),/формату/)
 assert.throws(()=>validateResponse('/analyses',[{id:'a',created_at:'now',manifest:{},result:{candidates:[{candidate:undefined}]}}]),/формату/)
 assert.throws(()=>validateResponse('/mvp/offers',{offers:[undefined],grid:{type:'FeatureCollection',features:[]}}),/формату/)
 assert.throws(()=>validateResponse('/projects',[{id:'p',name:'p'}]),/формату/)
})
test('allow empty lists and valid new report responses',()=>{
 for(const path of ['/projects','/analyses','/location-reports'])validateResponse(path,[])
 validateResponse('/settings',{config:{timezone:'Europe/Moscow'}})
 validateResponse('/location-reports/preparations/id',{id:'id',state:'completed',result:{}})
})
