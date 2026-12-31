// R3 US21 quality gate UI contract — provided by owner 3 for owner 5 integration.
// Read-only presentation of the `gate` object returned by task API, dashboard
// and JSON report; never recomputes a verdict on the client.
export const GATE_LABELS = {
  pass: '通过',
  fail: '未通过',
  inconclusive: '无法判定',
  disabled: '未启用',
}

export const GATE_HINTS = {
  pass: '冻结政策中的必需指标达标，样本充足且无阻断故障；观察指标不参与准入。',
  fail: '有效数据充足，至少一项必需指标低于阈值。',
  inconclusive: '存在缺失 / 裁判未知、有效样本不足、运行故障或重试子集，不能得出通过结论；未知值保留为空，不按 0 处理。',
  disabled: '门禁未启用；旧版 R2 任务无配置快照时显示「旧版未评估」，不补判历史结论。',
}

export const GATE_METRICS = [
  { key: 'recall', label: 'Recall' },
  { key: 'precision', label: 'Precision' },
  { key: 'faithfulness', label: 'Faithfulness' },
  { key: 'relevancy', label: 'Relevancy' },
]

export function gateClass(gate) {
  return 'gate-' + ((gate && gate.status) || 'disabled')
}

export function gateTitle(gate) {
  if (gate && gate.legacy) return '历史规则未评估'
  const status = (gate && gate.status) || 'disabled'
  if(status==='inconclusive'&&(gate?.machine_status==='pass'||gate?.reasons?.some(r=>r.includes('需独立人工复核'))))return '机器达标 · 待人工复核'
  return GATE_LABELS[status] || status
}

export function fmtGateScore(v) {
  return v === null || v === undefined ? '未知 / 未评分' : Number(v).toFixed(4)
}

// Vue template fragment: show per-metric value, threshold, effective denominator
// and status reasons. Integrate into task detail / report / archive drill-down.
export const gatePanel = `
<section class="card section gate-panel" :class="gateClass(task.gate)">
  <div class="section-heading">
    <div>
      <h2>质量门禁 · {{ gateTitle(task.gate) }}</h2><button class="link" @click="openTaskReview">进入独立人工复核 →</button>
      <p class="muted">判定时间 {{ task.gate?.evaluated_at || '无' }} · 配置版本 {{ task.gate?.config_version ?? '旧版无快照' }} · 最低有效样本数 {{ task.gate?.minimum_scored_samples ?? '无快照' }}</p>
    </div>
    <span class="gate-badge" :class="gateClass(task.gate)">{{ gateTitle(task.gate) }}</span>
  </div>
  <div class="table-wrap"><table>
    <thead><tr><th>指标</th><th>实测值</th><th>阈值</th><th>有效分母</th><th>判定</th></tr></thead>
    <tbody><tr v-for="m in GATE_METRICS" :key="m.key">
      <td>{{ m.label }}</td>
      <td>{{ fmtGateScore(task.gate?.metrics?.[m.key]) }}</td>
      <td>{{task.gate?.observation_metrics?.includes(m.key)?'仅观察':fmtGateScore(task.gate?.thresholds?.[m.key])}}</td>
      <td>{{ task.gate?.denominators?.[m.key] ?? '-' }}</td>
      <td>{{ task.gate?.observation_metrics?.includes(m.key)?'不参与准入':task.gate?.metrics?.[m.key] == null ? '未知' : (task.gate?.thresholds?.[m.key] != null && task.gate.metrics[m.key] < task.gate.thresholds[m.key] ? '低于阈值' : '达标') }}</td>
    </tr></tbody>
  </table></div>
  <p class="footnote">{{ task.gate?.machine_status==='pass'?'机器指标与样本数量已达标；按当前规则仍需独立人工复核，此状态不代表已获准发布。':GATE_HINTS[task.gate?.status || 'disabled'] }}</p>
  <ul v-if="task.gate?.reasons?.length" class="gate-reasons"><li v-for="(r,i) in task.gate.reasons" :key="i">{{ r }}</li></ul>
</section>
`

export const gateCss = `
.gate-badge{display:inline-block;padding:5px 12px;border-radius:6px;font-size:12px;font-weight:600;white-space:nowrap}
.gate-pass .gate-badge{background:#e7f5ea;color:#2c7a4b}
.gate-fail .gate-badge{background:#fdecea;color:#b13a2c}
.gate-inconclusive .gate-badge{background:#fbf4e2;color:#8c6a22}
.gate-disabled .gate-badge{background:#eef1ee;color:#6f7c73}
.gate-reasons{margin:8px 0 0;padding-left:20px;font-size:12px;color:#77847c}
`

export default {
  data: () => ({
    gateConfig: null,
    gateForm: { enabled: false, policy:'unified_v2', thresholds: {}, minimum_scored_samples: 30, minimum_refusal_samples:5, refusal_correct_rate:.95 },
    archiveFilter: { dataset_id: '', version_id: '', start: '', end: '', gate_status: '', task_status: '', limit: 20, offset: 0 },
    archiveResult: { total: 0, items: [] },
    archiveDetail: null,
    GATE_LABELS, GATE_HINTS, GATE_METRICS,
  }),
  methods: {
    gateClass, gateTitle, fmtGateScore,
    async loadGateConfig() {
      this.gateConfig = await this.api('/gate/config')
      this.gateForm = { enabled: this.gateConfig.enabled, thresholds: { ...this.gateConfig.thresholds }, minimum_scored_samples: this.gateConfig.minimum_scored_samples,policy:this.gateConfig.policy||'four_metric_v1',minimum_refusal_samples:this.gateConfig.minimum_refusal_samples||5,refusal_correct_rate:this.gateConfig.refusal_correct_rate??.95 }
    },
    async saveGateConfig() {
      await this.action(async () => {
        const thresholds = Object.fromEntries(GATE_METRICS.filter(m => (this.gateForm.policy!=='unified_v2'||m.key!=='precision')&&this.gateForm.thresholds[m.key] !== '' && this.gateForm.thresholds[m.key] != null).map(m => [m.key, Number(this.gateForm.thresholds[m.key])]))
        if (this.gateForm.enabled && (Object.keys(thresholds).length !== (this.gateForm.policy==='unified_v2'?3:4) || GATE_METRICS.filter(m=>this.gateForm.policy!=='unified_v2'||m.key!=='precision').some(m => !Number.isFinite(thresholds[m.key]) || thresholds[m.key] < 0 || thresholds[m.key] > 1))) throw Error('启用时请为必需指标填写0—1之间的阈值')
        this.gateConfig = await this.api('/gate/config', { method: 'PUT', body: JSON.stringify({ enabled: this.gateForm.enabled, thresholds, minimum_scored_samples: Number(this.gateForm.minimum_scored_samples),policy:this.gateForm.policy,minimum_refusal_samples:this.gateForm.minimum_refusal_samples,refusal_correct_rate:this.gateForm.refusal_correct_rate }) })
        this.gateForm = { enabled: this.gateConfig.enabled, thresholds: { ...this.gateConfig.thresholds }, minimum_scored_samples: this.gateConfig.minimum_scored_samples,policy:this.gateConfig.policy||'four_metric_v1',minimum_refusal_samples:this.gateConfig.minimum_refusal_samples||5,refusal_correct_rate:this.gateConfig.refusal_correct_rate??.95 }
        this.notice = '门禁配置已保存；后续新任务使用新配置，历史任务保持原判定。'
      })
    },
    async loadArchive() {
      const q = new URLSearchParams(Object.entries(this.archiveFilter).filter(([, v]) => v !== '' && v != null))
      this.archiveResult = await this.api('/archive?newest_first=true&' + q.toString())
    },
    async searchArchive() { await this.action(() => this.loadArchive()) },
    async openArchive(id) { await this.action(async () => { this.archiveDetail = await this.api('/archive/' + id) }) },
    async archivePage(delta) { this.archiveFilter.offset = Math.max(0, this.archiveFilter.offset + delta * Number(this.archiveFilter.limit)); await this.searchArchive() },
  },
}

export const gateView=`<template v-if="page==='gate'"><section class="card section"><div class="section-heading"><div><span class="eyebrow green">QUALITY POLICY</span><h2>统一标准，明确放行条件。</h2><p class="policy-intro">按固定政策判断回答质量。检索精确率作为观察指标，避免切换 top-k 后出现同样正确却被误拦截的情况。</p></div><span class="pill">配置版本 {{gateConfig?.config_version||0}}</span></div><form @submit.prevent="saveGateConfig"><label class="check"><input v-model="gateForm.enabled" type="checkbox" :disabled="!admin">为新评测启用质量门禁</label><label>门禁政策<select v-model="gateForm.policy" :disabled="!admin"><option value="unified_v2">统一质量政策 v2（推荐）</option><option value="four_metric_v1">历史四指标政策 v1</option></select></label><div class="policy-cards"><article v-for="m in GATE_METRICS.filter(m=>gateForm.policy!=='unified_v2'||m.key!=='precision')"><label>{{{recall:'检索召回率',precision:'检索精确率',faithfulness:'回答忠实度',relevancy:'问题相关性'}[m.key]}} ≥<input v-model.number="gateForm.thresholds[m.key]" type="number" min="0" max="1" step="0.01" :disabled="!admin" :required="gateForm.enabled"></label><p>{{{recall:'应找到的金标证据被检索到的比例。',precision:'历史政策：分母固定为K。',faithfulness:'回答事实得到实际生成上下文支持的程度。',relevancy:'对用户明确所问信息的覆盖与专注程度。'}[m.key]}}</p></article></div><div class="form-grid"><label>每项最低有效评分数<input v-model.number="gateForm.minimum_scored_samples" type="number" min="1" max="100000" :disabled="!admin" required></label><template v-if="gateForm.policy==='unified_v2'"><label>拒答正确率 ≥<input v-model.number="gateForm.refusal_correct_rate" type="number" min="0" max="1" step="0.01" :disabled="!admin"></label><label>最少有效拒答题数<input v-model.number="gateForm.minimum_refusal_samples" type="number" min="1" :disabled="!admin"></label></template></div><div class="setup-note"><b>同时满足，才有资格进入人工验收</b><ul class="rule-list"><li>必需指标达标，且每项有效样本达到下限。</li><li>执行故障、裁判未知、重试子集均不能通过。</li><li v-if="gateForm.policy==='unified_v2'">单题忠实度为零会单独阻断，不能靠均分掩盖。</li><li v-if="gateForm.policy==='unified_v2'">含拒答场景时须满足拒答正确率与拒答样本下限。</li><li>证据裁判达标后仍需具名人工复核，不自动发布。</li></ul></div><p class="footnote">阈值为试运行质量政策，尚未经业务人工金标校准。保存仅影响之后的新任务；历史任务保留冻结政策。不同业务的风险要求仍需评审。</p><button class="primary" v-if="admin" :disabled="busy">保存政策与阈值</button></form></section><section class="card section" v-if="gateForm.policy==='unified_v2'"><h2>为什么检索精确率只观察？</h2><p class="policy-intro">每题只有1个金标时，top-k=5即使命中正确证据也只有20%；top-k=10则只有10%。它适合在相同口径下分析检索冗余，不能直接用同一固定阈值跨参数准入。</p></section></template>`

export const archiveView = `
<template v-if="page==='archive'"><section class="card section"><div class="section-heading"><div><h2>报告归档检索</h2><p class="muted">只返回任务摘要、四项指标与门禁结论；逐题问答和授权原文不会出现在列表中。</p></div></div><form class="filter-grid" @submit.prevent="searchArchive"><label>题集<select v-model="archiveFilter.dataset_id"><option value="">全部题集</option><option v-for="d in datasets" :value="d.id">{{d.name}}{{d.archived?'（已归档）':''}}</option></select></label><label>冻结版本 ID<input v-model="archiveFilter.version_id" type="number" min="1"></label><label>开始日期<input v-model="archiveFilter.start" type="date"></label><label>结束日期<input v-model="archiveFilter.end" type="date"></label><label>门禁状态<select v-model="archiveFilter.gate_status"><option value="">全部</option><option value="pass">通过</option><option value="fail">未通过</option><option value="inconclusive">无法判定</option><option value="disabled">未启用</option></select></label><label>任务状态<select v-model="archiveFilter.task_status"><option value="">全部</option><option value="completed">已完成</option><option value="completed_with_errors">完成有异常</option><option value="failed">失败</option><option value="interrupted">中断</option></select></label><button class="primary" :disabled="busy">检索归档</button></form><p class="muted">共 {{archiveResult.total}} 条 · 当前偏移 {{archiveFilter.offset}}</p><div class="table-wrap"><table><thead><tr><th>任务</th><th>数据集 / 冻结版本</th><th>状态</th><th>门禁</th><th>Recall</th><th>Precision</th><th>Faithfulness</th><th>Relevancy</th><th></th></tr></thead><tbody><tr v-for="a in archiveResult.items" :key="a.task_id"><td>#{{a.task_id}}<br><small>{{a.created_at}}</small></td><td>{{a.dataset_name||('数据集 '+a.dataset_id)}}<br><small>{{a.version_label||a.dataset_version}}</small></td><td>{{STATUS[a.status]||a.status}}</td><td><span class="gate-badge" :class="'gate-'+a.gate_status">{{GATE_LABELS[a.gate_status]||a.gate_status}}</span></td><td>{{experimentFmt(a.metrics.recall)}}</td><td>{{experimentFmt(a.metrics.precision)}}</td><td>{{experimentFmt(a.metrics.faithfulness)}}</td><td>{{experimentFmt(a.metrics.relevancy)}}</td><td><button class="link" @click="openArchive(a.task_id)">摘要详情</button></td></tr><tr v-if="!archiveResult.items.length"><td colspan="9" class="muted">没有符合条件的归档任务。</td></tr></tbody></table></div><div class="actions"><button @click="archivePage(-1)" :disabled="archiveFilter.offset===0||busy">上一页</button><button @click="archivePage(1)" :disabled="archiveFilter.offset+Number(archiveFilter.limit)>=archiveResult.total||busy">下一页</button></div></section><section v-if="archiveDetail" class="card section"><div class="section-heading"><h2>任务 #{{archiveDetail.task_id}} · 安全摘要</h2><button @click="archiveDetail=null">关闭</button></div><p>门禁：{{gateTitle(archiveDetail.gate)}}</p><p v-for="reason in archiveDetail.gate.reasons">{{reason}}</p><div class="mini-metrics"><div><span>有效检索评分</span><b>{{archiveDetail.scored_count||0}} 条</b></div><div><span>有效裁判评分</span><b>{{archiveDetail.judge_scored_count||0}} 条</b></div><div><span>未知评分</span><b>{{archiveDetail.judge_unknown_count||0}} 条</b></div></div><div class="actions"><button class="primary" @click="openStudioTask(archiveDetail.task_id)">查看证据与导出报告 →</button></div><details><summary>查看版本与参数摘要</summary><pre>{{pretty(archiveDetail)}}</pre></details></section></template>`
