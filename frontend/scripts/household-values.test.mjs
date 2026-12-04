import test from 'node:test'
import assert from 'node:assert/strict'
import {householdRows,usableHouseholdPopulation} from '../src/householdValues.ts'

const cell=properties=>({properties:{valid_area_m2:250000,...properties}})

test('NoData, booleans and invalid area are excluded while measured zero remains valid',()=>{
 const rows=householdRows([cell({people:null}),cell({people:true}),cell({people:0}),cell({people:50,valid_area_m2:0}),cell({people:-1})],'total',2.5)
 assert.equal(rows.length,1);assert.equal(rows[0].i,2);assert.equal(rows[0].households,0)
})
test('an explicit missing direct household value is not fabricated from population',()=>{
 const rows=householdRows([cell({households_total:null,people:100}),cell({households_total:10,people:null}),cell({people:100})],'total',2.5)
 assert.deepEqual(rows.map(r=>r.households),[10,40]);assert.deepEqual(rows.map(r=>r.method),['source','model'])
 assert.ok(Number.isNaN(rows[0].people))
})
test('household composition requires valid spatial evidence',()=>{
 assert.equal(householdRows([cell({people:100,households_family:null}),cell({people:100})],'family',2.5).length,0)
 assert.equal(householdRows([cell({households_family:4})],'family',2.5)[0].households,4)
})
test('partial positive coverage remains usable while NoData triggers source fallback',()=>{
 assert.equal(usableHouseholdPopulation({status:'partial',features:[cell({people:0})]}),true)
 assert.equal(usableHouseholdPopulation({status:'available',features:[cell({people:null})]}),false)
 assert.equal(usableHouseholdPopulation({status:'no_data',features:[cell({people:0})]}),false)
})
