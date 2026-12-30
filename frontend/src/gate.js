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
  pass: '四项必需指标均达到阈值，且有效评分样本充足，无阻断性运行故障。',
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
  if (gate && gate.legacy) return '旧版未评估（disabled）'
  const status = (gate && gate.status) || 'disabled'
  return `${GATE_LABELS[status] || status}（${status}）`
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
      <h2>质量门禁 · {{ gateTitle(task.gate) }}</h2>
      <p class="muted">判定时间 {{ task.gate?.evaluated_at || '无' }} · 配置版本 {{ task.gate?.config_version ?? '旧版无快照' }} · 最低有效样本数 {{ task.gate?.minimum_scored_samples ?? '无快照' }}</p>
    </div>
    <span class="gate-badge" :class="gateClass(task.gate)">{{ gateTitle(task.gate) }}</span>
  </div>
  <div class="table-wrap"><table>
    <thead><tr><th>指标</th><th>实测值</th><th>阈值</th><th>有效分母</th><th>判定</th></tr></thead>
    <tbody><tr v-for="m in GATE_METRICS" :key="m.key">
      <td>{{ m.label }}</td>
      <td>{{ fmtGateScore(task.gate?.metrics?.[m.key]) }}</td>
      <td>{{ fmtGateScore(task.gate?.thresholds?.[m.key]) }}</td>
      <td>{{ task.gate?.denominators?.[m.key] ?? '-' }}</td>
      <td>{{ task.gate?.metrics?.[m.key] == null ? '未知' : (task.gate?.thresholds?.[m.key] != null && task.gate.metrics[m.key] < task.gate.thresholds[m.key] ? '低于阈值' : '达标') }}</td>
    </tr></tbody>
  </table></div>
  <p class="footnote">{{ GATE_HINTS[task.gate?.status || 'disabled'] }}</p>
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
    gateForm: { enabled: false, thresholds: {}, minimum_scored_samples: 1 },
    archiveFilter: { dataset_id: '', version_id: '', start: '', end: '', gate_status: '', task_status: '', limit: 20, offset: 0 },
    archiveResult: { total: 0, items: [] },
    archiveDetail: null,
    GATE_LABELS, GATE_HINTS, GATE_METRICS,
  }),
  methods: {
    gateClass, gateTitle, fmtGateScore,
    async loadGateConfig() {
      this.gateConfig = await this.api('/gate/config')
      this.gateForm = { enabled: this.gateConfig.enabled, thresholds: { ...this.gateConfig.thresholds }, minimum_scored_samples: this.gateConfig.minimum_scored_samples }
    },
    async saveGateConfig() {
      await this.action(async () => {
        const thresholds = Object.fromEntries(GATE_METRICS.filter(m => this.gateForm.thresholds[m.key] !== '' && this.gateForm.thresholds[m.key] != null).map(m => [m.key, Number(this.gateForm.thresholds[m.key])]))
        if (this.gateForm.enabled && (Object.keys(thresholds).length !== GATE_METRICS.length || GATE_METRICS.some(m => !Number.isFinite(thresholds[m.key]) || thresholds[m.key] < 0 || thresholds[m.key] > 1))) throw Error('启用时四项门禁阈值都要填写 0—1 之间的数值')
        this.gateConfig = await this.api('/gate/config', { method: 'PUT', body: JSON.stringify({ enabled: this.gateForm.enabled, thresholds, minimum_scored_samples: Number(this.gateForm.minimum_scored_samples) }) })
        this.gateForm = { enabled: this.gateConfig.enabled, thresholds: { ...this.gateConfig.thresholds }, minimum_scored_samples: this.gateConfig.minimum_scored_samples }
        this.notice = '门禁配置已保存；后续新任务使用新配置，历史任务保持原判定。'
      })
    },
    async loadArchive() {
      const q = new URLSearchParams(Object.entries(this.archiveFilter).filter(([, v]) => v !== '' && v != null))
      this.archiveResult = await this.api('/archive?' + q.toString())
    },
    async searchArchive() { await this.action(() => this.loadArchive()) },
    async openArchive(id) { await this.action(async () => { this.archiveDetail = await this.api('/archive/' + id) }) },
    async archivePage(delta) { this.archiveFilter.offset = Math.max(0, this.archiveFilter.offset + delta * Number(this.archiveFilter.limit)); await this.searchArchive() },
  },
}

export const gateView = `
<template v-if="page==='gate'"><section class="card section"><div class="section-heading"><div><h2>四项质量门禁</h2><p class="muted">每项阈值 0—1；未评分、故障或有效样本不足时显示“无法判定”，不会自动通过。</p></div><span class="badge">配置版本 {{gateConfig?.config_version??0}}</span></div><form @submit.prevent="saveGateConfig"><label class="check"><input v-model="gateForm.enabled" type="checkbox" :disabled="!admin">启用门禁</label><div class="form-grid"><label v-for="m in GATE_METRICS" :key="m.key">{{m.label}} 阈值<input v-model.number="gateForm.thresholds[m.key]" type="number" min="0" max="1" step="0.01" :disabled="!admin" :required="gateForm.enabled"></label><label>每项最低有效样本数<input v-model.number="gateForm.minimum_scored_samples" type="number" min="1" max="100000" :disabled="!admin" required></label></div><p class="footnote">门禁只用于新创建的评测任务。旧任务无配置快照时标记为“旧版未评估”；修改配置不会重算旧任务。</p><button v-if="admin" class="primary" :disabled="busy">保存门禁配置</button></form></section></template>`

export const archiveView = `
<template v-if="page==='archive'"><section class="card section"><div class="section-heading"><div><h2>报告归档检索</h2><p class="muted">只返回任务摘要、四项指标与门禁结论；逐题问答和授权原文不会出现在列表中。</p></div></div><form class="filter-grid" @submit.prevent="searchArchive"><label>数据集 ID<input v-model="archiveFilter.dataset_id" type="number" min="1"></label><label>冻结版本 ID<input v-model="archiveFilter.version_id" type="number" min="1"></label><label>开始日期<input v-model="archiveFilter.start" type="date"></label><label>结束日期<input v-model="archiveFilter.end" type="date"></label><label>门禁状态<select v-model="archiveFilter.gate_status"><option value="">全部</option><option value="pass">通过</option><option value="fail">未通过</option><option value="inconclusive">无法判定</option><option value="disabled">未启用</option></select></label><label>任务状态<select v-model="archiveFilter.task_status"><option value="">全部</option><option value="completed">已完成</option><option value="completed_with_errors">完成有异常</option><option value="failed">失败</option><option value="interrupted">中断</option></select></label><button class="primary" :disabled="busy">检索归档</button></form><p class="muted">共 {{archiveResult.total}} 条 · 当前偏移 {{archiveFilter.offset}}</p><div class="table-wrap"><table><thead><tr><th>任务</th><th>数据集 / 冻结版本</th><th>状态</th><th>门禁</th><th>Recall</th><th>Precision</th><th>Faithfulness</th><th>Relevancy</th><th></th></tr></thead><tbody><tr v-for="a in archiveResult.items" :key="a.task_id"><td>#{{a.task_id}}<br><small>{{a.created_at}}</small></td><td>{{a.dataset_name||('数据集 '+a.dataset_id)}}<br><small>{{a.version_label||a.dataset_version}}</small></td><td>{{a.status}}</td><td><span class="gate-badge" :class="'gate-'+a.gate_status">{{GATE_LABELS[a.gate_status]||a.gate_status}}</span></td><td>{{experimentFmt(a.metrics.recall)}}</td><td>{{experimentFmt(a.metrics.precision)}}</td><td>{{experimentFmt(a.metrics.faithfulness)}}</td><td>{{experimentFmt(a.metrics.relevancy)}}</td><td><button class="link" @click="openArchive(a.task_id)">摘要详情</button></td></tr><tr v-if="!archiveResult.items.length"><td colspan="9" class="muted">没有符合条件的归档任务。</td></tr></tbody></table></div><div class="actions"><button @click="archivePage(-1)" :disabled="archiveFilter.offset===0||busy">上一页</button><button @click="archivePage(1)" :disabled="archiveFilter.offset+Number(archiveFilter.limit)>=archiveResult.total||busy">下一页</button></div></section><section v-if="archiveDetail" class="card section"><div class="section-heading"><h2>任务 #{{archiveDetail.task_id}} · 安全摘要</h2><button @click="archiveDetail=null">关闭</button></div><p>门禁：{{gateTitle(archiveDetail.gate)}}</p><p v-for="reason in archiveDetail.gate.reasons">{{reason}}</p><pre>{{pretty(archiveDetail)}}</pre></section></template>`
