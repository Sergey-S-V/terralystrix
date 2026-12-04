import test from 'node:test'
import assert from 'node:assert/strict'
import {expandBusinessResult} from '../src/businessPayload.ts'
test('shared business data decodes losslessly and validates references',()=>{
 const value={encoding:'business-shared-values/1',shared_values:[{check:400},['NoData']],cells:[{id:'1',categories:{bakery:{score:0,scenarios:{base:{profit_rub:null}},shared_refs:{assumptions:0,gaps:1}}}}]}
 const result=expandBusinessResult(value)
 assert.equal(result.cells[0].categories.bakery.assumptions.check,400)
 assert.equal(result.cells[0].categories.bakery.score,0)
 assert.equal(result.cells[0].categories.bakery.scenarios.base.profit_rub,null)
 assert.equal(value.cells[0].categories.bakery.assumptions,undefined)
 value.cells[0].categories.bakery.shared_refs.assumptions=99
 assert.throws(()=>expandBusinessResult(value),/Повреждены/)
 assert.equal(expandBusinessResult(null),null)
})
