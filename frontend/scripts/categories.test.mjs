import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import {Category,categoryRows,categorySelection,categoryRoot,financialCategories,specificCategoryLabels,restoredCategorySelection} from '../src/categories.ts'

test('frontend enum and labels match the canonical backend registry exactly',()=>{
 const canonical=JSON.parse(fs.readFileSync(new URL('../../backend/app/category_registry.json',import.meta.url),'utf8'))
 assert.deepEqual(categoryRows,canonical.categories)
 assert.deepEqual(Object.values(Category),canonical.categories.map(r=>r.id))
 assert.ok(categoryRows.length>70)
})
test('saved single selections migrate and multiple selections remain a union',()=>{
 assert.deepEqual(categorySelection('bakery,pharmacy,bakery'),['bakery','pharmacy'])
 assert.deepEqual(categorySelection('coffee'),['coffee'])
 assert.deepEqual(categorySelection(['car_wash','invalid','retail']),['car_wash','retail'])
 assert.equal(categoryRoot('nails'),'services')
 assert.deepEqual(specificCategoryLabels(['services','beauty','nails']),['Маникюр и педикюр'])
})
test('every registry category supports automatic financial scenarios',()=>{
 assert.deepEqual(new Set(financialCategories),new Set(Object.values(Category)))
 assert.ok(financialCategories.includes('bakery'))
})
test('explicit all-category reset survives a stale saved project view',()=>{
 assert.deepEqual(restoredCategorySelection({categoryIds:[]},'pharmacy'),[])
 assert.deepEqual(restoredCategorySelection({categoryIds:['bakery','pharmacy']},'retail'),['bakery','pharmacy'])
 assert.deepEqual(restoredCategorySelection({businessCategory:'coffee'},'retail'),['coffee'])
 assert.deepEqual(restoredCategorySelection({},'retail'),['retail'])
})
