import assert from 'node:assert/strict'
import review from './src/review-workbench.js'
const data=review.data()
assert.equal(data.blindForm.faithfulness,null)
assert.equal(data.blindForm.relevancy,null)
assert.equal(data.blindForm.decision,'')
let paths=[]
const instance={...data,modal:'',busy:false,action:fn=>fn(),api:async path=>{paths.push(path);return {result_id:1,task_id:8,question:'Who?',answer:'A',contexts:[],fingerprint:'test',score_applicable:true}}}
await review.methods.openBlindReview.call(instance,{result_id:1})
assert.deepEqual(paths,['/results/1/blind-review'])
assert.equal(instance.blindComparison,null)
assert.equal(instance.blindSaved,false)
assert.equal(instance.blindForm.faithfulness,null)
assert(!('machine' in instance.blind))
let sent=null
instance.blindForm={decision:'approve',faithfulness:.8,relevancy:.9,reason:'Independently checked evidence and conditions.'}
instance.api=async(path,opts)=>{
 paths.push(path)
 if(opts?.method==='POST'){sent=JSON.parse(opts.body);return {task_id:8,items:[{result_id:1,review:{decision:'approve'}}]}}
 if(path.includes('review-comparison'))return {machine:{faithfulness:.2,relevancy:.3}}
 return {groups:{}}
}
await review.methods.saveBlindReview.call(instance,false)
assert.equal(sent.reviewer_kind,'human')
assert.equal(sent.review_method,'blind-interface-v1')
assert.equal(sent.faithfulness,.8)
assert.equal(instance.blindSaved,true)
assert.equal(instance.blindComparison.machine.faithfulness,.2)
assert(paths.indexOf('/results/1/review-comparison')>paths.indexOf('/results/1/human-review'))
const fields=review.computed.reviewProgress.call({currentHumanReview:{progress:{total:52,human_reviewed:0,ai_reviewed:52}}})
assert.equal(fields.human_reviewed,0)
assert.equal(fields.ai_reviewed,52)
const list=review.computed.workbenchRows.call({currentHumanReview:{items:[{result_id:1,review:null,ai_review:{decision:'approve'}}]},results:[{result_id:1,case:{scenario:'positive'}}],reviewSource:'human',reviewScenario:'',reviewFilter:'pending'})
assert.equal(list.length,1)
assert.equal(list[0].reviewRecord,null)
console.log('Blind form starts empty; machine comparison unlocks after submit; AI records do not reduce human pending count.')
