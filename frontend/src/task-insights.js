// Read-only explanations of stored results; never changes scores or approvals.
export function precisionBreakdown(results, topK) {
  const k = Number.isInteger(topK) && topK > 0 ? topK : 5
  const eligible = results.filter(r => Number.isFinite(r.metrics?.recall))
  const goldCount = r => new Set((r.case.references || []).map(x => JSON.stringify([x.doc_id, x.chunk_id]))).size
  const hits = eligible.reduce((sum, r) => sum + (r.metrics.hits || []).length, 0)
  const gold = eligible.reduce((sum, r) => sum + goldCount(r), 0)
  const ceilingHits = eligible.reduce((sum, r) => sum + Math.min(k, goldCount(r)), 0)
  const slots = eligible.length * k
  return {k, count: eligible.length, hits, gold, slots,
    returned: eligible.reduce((sum, r) => sum + (r.metrics.retrieved || []).length, 0),
    ceiling: slots ? ceilingHits / slots : null}
}

export function refusalOutcome(result) {
  if (result.response.status === 'refused') return '正确拒答'
  if (result.response.status === 'answered') return '应拒答却作答'
  return '执行异常，未形成有效拒答结论'
}

export const precisionPanel = `
<section class="card section metric-explainer">
  <h2>检索精确率 P@{{precisionDetail.k}} 怎么算？</h2>
  <p><b>每题 P@k = 首轮前 k 个候选中命中的金标片段数 ÷ k</b>，再对有效检索题取平均。以文档 ID 与片段 ID 的组合核对，不按回答措辞判断。</p>
  <div class="mini-metrics"><div><span>有效检索题</span><b>{{precisionDetail.count}} 题</b></div><div><span>命中金标</span><b>{{precisionDetail.hits}} / {{precisionDetail.gold}} 个</b></div><div><span>固定检索槽位</span><b>{{precisionDetail.count}} × {{precisionDetail.k}} = {{precisionDetail.slots}}</b></div><div><span>当前金标下的最高 P@k</span><b>{{fmt(precisionDetail.ceiling)}}</b></div></div>
  <p v-if="precisionDetail.slots">本次：{{precisionDetail.hits}} ÷ {{precisionDetail.slots}} = <b>{{fmt(summary.precision)}}</b>。实际返回 {{precisionDetail.returned}} 个候选；不足 k 个的空槽位也未命中，分母仍按 k 计算。</p>
  <p class="footnote">它不是回答正确率。每题只标 1 个证据且 k=5 时，即使全找到，P@5 也只有 20%。未列入金标的候选不一定完全无关，可能是背景或其他有效证据；完整相关性需补充候选相关性标注。不要只为提高这个数降低 k，多证据问题可能因此漏召回。</p>
  <p class="footnote">当前统一门禁中，Precision 仅观察；Recall、忠实度、相关性、拒答表现和有效样本数参与准入。</p>
</section>`

export const refusalPanel = `
<section v-if="resultTab==='refusal'" class="card section">
  <div class="section-heading"><div><h2>边界拒答 · {{refusalResults.length}} 题</h2><p class="muted">核对知识库无依据时，问答服务是否拒绝编造答案。</p></div></div>
  <div class="mini-metrics"><div><span>应拒答题</span><b>{{summary.refusal_total_count||0}}</b></div><div><span>有效拒答评测</span><b>{{summary.refusal_scored_count||0}}</b></div><div><span>正确拒答</span><b>{{refusalResults.filter(r=>r.response.status==='refused').length}}</b></div><div><span>拒答正确率</span><b>{{fmt(summary.refusal_correct_rate)}}</b></div></div>
  <p class="footnote">拒答题没有金标证据，检索召回、精确率、忠实度和相关性显示“不适用”；它们由拒答正确率单独评价，不算漏评分。执行故障另计。</p>
  <div v-if="!refusalResults.length" class="empty">此冻结题集未包含边界拒答题。添加到新版本后重新评测，历史结果不会补造。</div>
  <article v-for="r in refusalResults" :key="r.result_id" class="subpanel refusal-case"><div class="section-heading"><b>{{r.case.external_id}} · {{r.case.question}}</b><span class="pill">{{refusalOutcome(r)}}</span></div><p><b>期望：</b>明确说明库内无依据，不编造规定。</p><p><b>实际：</b>{{r.response.answer||'无回答'}}</p><button class="link" @click="inspectResult(r)">查看请求与证据 →</button></article>
</section>`

export const taskHumanReviewPanel = `
<section v-if="resultTab==='review'" class="card section">
  <div class="section-heading"><div><h2>质量门禁 · 独立人工复核</h2><p class="muted">逐条核对问题、回答及原文；人工分数单独留痕，保留机器原分。</p></div><button @click="openTaskReview" :disabled="busy">刷新复核进度</button></div>
  <p v-if="!currentHumanReview" class="setup-note">正在加载复核状态；若请求失败，请点击刷新复核进度。</p>
  <template v-else><div class="mini-metrics"><div><span>全部结果</span><b>{{currentHumanReview.items.length}}</b></div><div><span>已具名复核</span><b>{{currentHumanReview.items.filter(x=>x.review).length}}</b></div><div><span>尚未复核</span><b>{{currentHumanReview.items.filter(x=>!x.review).length}}</b></div><div><span>人工验收</span><b>{{currentHumanReview.status==='human_approved'?'通过':'未放行'}}</b></div></div>
  <p class="setup-note">{{admin||user?.role==='business'?'用下方“核对 / 填写复核”打开单题，在复核表中填写分数、结论和至少十字的证据说明。':'当前账号仅可查看；管理员或业务复核员可以提交具名复核。'}}拒答题只核对拒答结论，不填写忠实度与相关性分数。确认制度边界口径不等于批准整套结果。</p>
  <details v-if="currentHumanReview.blockers.length"><summary>查看尚未放行的原因</summary><ul><li v-for="b in currentHumanReview.blockers">{{b}}</li></ul></details>
  <div class="table-wrap"><table><thead><tr><th>编号 / 场景</th><th>问题</th><th>复核状态</th><th>具名复核人</th><th></th></tr></thead><tbody><tr v-for="r in taskReviewRows" :key="r.result_id"><td>{{r.case.external_id}}<br><small>{{SCENES[r.case.scenario]}}</small></td><td>{{r.case.question}}</td><td>{{r.review?.decision==='approve'?'已同意':r.review?.decision==='reject'?'已拒绝':'未复核'}}</td><td>{{r.review?.reviewer||'—'}}</td><td><button class="link" @click="inspectForReview(r)">{{admin||user?.role==='business'?'核对 / 填写复核':'查看复核'}}</button></td></tr></tbody></table></div></template>
</section>`
