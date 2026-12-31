import assert from 'node:assert/strict'
import fs from 'node:fs'
import {precisionBreakdown, refusalOutcome} from './src/task-insights.js'
import studio from './src/studio.js'

const originalPath=new URL('../data/exports/HR原文验收题集-v2/任务8-完整评测报告.json',import.meta.url)
const portablePath=new URL('../fixtures/delivery-demo/recorded-task.json',import.meta.url)
const report=JSON.parse(fs.readFileSync(fs.existsSync(originalPath)?originalPath:portablePath,'utf8'))
const original=JSON.stringify(report)
const detail=precisionBreakdown(report.results,report.snapshot.parameters.top_k)
assert.deepEqual(detail,{k:5,count:46,hits:51,gold:51,slots:230,returned:209,ceiling:51/230})
assert(Math.abs(detail.ceiling-report.summary.precision)<1e-12)
const refusal=report.results.filter(r=>r.case.expected_refusal)
assert.equal(refusal.length,6)
assert(refusal.every(r=>refusalOutcome(r)==='正确拒答'))
assert.equal(refusalOutcome({response:{status:'answered'}}),'应拒答却作答')
assert.equal(refusalOutcome({response:{status:'timeout'}}),'执行异常，未形成有效拒答结论')
const scope={task:{id:8},resultTab:'overview',humanReview:null,action:fn=>fn(),api:async path=>{assert.equal(path,'/tasks/8/human-review');return {task_id:8,items:[]}}}
await studio.methods.openTaskReview.call(scope)
assert.equal(scope.resultTab,'review')
assert.equal(scope.humanReview.task_id,8)
assert.equal(studio.computed.currentHumanReview.call({...scope,task:{id:7}}),null)
let finish
scope.api=()=>new Promise(resolve=>{finish=resolve})
const pending=studio.methods.openTaskReview.call(scope)
scope.task={id:9}
finish({task_id:8,items:[]})
await pending
assert.equal(studio.computed.currentHumanReview.call(scope),null)
assert.equal(JSON.stringify(report),original)
console.log('Task 8: 6 refusal cases, 51/230 Precision@5, review navigation and cross-task isolation verified; no scores or approvals changed.')
