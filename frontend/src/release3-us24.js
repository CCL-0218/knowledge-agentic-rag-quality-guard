import { getInstanceByDom } from 'echarts/core'

const METRICS = [
  ['recall', 'Recall@k'],
  ['precision', 'Precision@k'],
  ['faithfulness', 'Faithfulness'],
  ['relevancy', 'Relevancy'],
]
const GATE_LABELS = {
  pass: '通过',
  fail: '未通过',
  inconclusive: '证据不足 / 待复核',
  disabled: '未启用',
  pending_integration: '待联调（不作通过结论）',
}

function loadImage(source) {
  return new Promise((resolve, reject) => {
    const image = new Image()
    image.onload = () => resolve(image)
    image.onerror = () => reject(new Error('图表图像生成失败'))
    image.src = source
  })
}

function roundedRect(context, x, y, width, height, radius = 18) {
  context.beginPath()
  context.roundRect(x, y, width, height, radius)
  context.fill()
}

function wrappedText(context, text, x, y, maxWidth, lineHeight, maxLines = 3) {
  const lines = []
  let line = ''
  for (const character of text) {
    if (context.measureText(line + character).width > maxWidth && line) {
      lines.push(line)
      line = character
      if (lines.length === maxLines - 1) break
    } else {
      line += character
    }
  }
  if (line && lines.length < maxLines) lines.push(line)
  lines.forEach((item, index) => context.fillText(item, x, y + index * lineHeight))
}

function utcLabel(value) {
  if (!value) return '未知'
  const date = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(value) ? value : value + 'Z')
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', {hour12: false})
}

function percent(value) {
  return value == null ? '未知 / 未评分' : `${(value * 100).toFixed(1)}%`
}

function ascii(value) {
  return Uint8Array.from(value, character => character.charCodeAt(0))
}

function joinBytes(parts) {
  const length = parts.reduce((sum, part) => sum + part.length, 0)
  const output = new Uint8Array(length)
  let offset = 0
  for (const part of parts) {
    output.set(part, offset)
    offset += part.length
  }
  return output
}

function canvasPdf(canvas) {
  const encoded = canvas.toDataURL('image/jpeg', 0.94).split(',')[1]
  const binary = atob(encoded)
  const image = new Uint8Array(binary.length)
  for (let index = 0; index < binary.length; index += 1) image[index] = binary.charCodeAt(index)
  const scale = Math.min(760 / canvas.width, 515 / canvas.height)
  const width = canvas.width * scale
  const height = canvas.height * scale
  const x = (842 - width) / 2
  const stream = `q ${width.toFixed(2)} 0 0 ${height.toFixed(2)} ${x.toFixed(2)} 40 cm /Im0 Do Q\n`
  const objects = [
    ascii('1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n'),
    ascii('2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n'),
    ascii('3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Resources << /XObject << /Im0 5 0 R >> >> /Contents 4 0 R >>\nendobj\n'),
    joinBytes([
      ascii(`4 0 obj\n<< /Length ${stream.length} >>\nstream\n`),
      ascii(stream),
      ascii('endstream\nendobj\n'),
    ]),
    joinBytes([
      ascii(`5 0 obj\n<< /Type /XObject /Subtype /Image /Width ${canvas.width} /Height ${canvas.height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${image.length} >>\nstream\n`),
      image,
      ascii('\nendstream\nendobj\n'),
    ]),
  ]
  const header = new Uint8Array([37, 80, 68, 70, 45, 49, 46, 52, 10, 37, 226, 227, 207, 211, 10])
  const offsets = [0]
  const parts = [header]
  let cursor = header.length
  for (const object of objects) {
    offsets.push(cursor)
    parts.push(object)
    cursor += object.length
  }
  const xrefOffset = cursor
  const xref = [
    `xref\n0 ${objects.length + 1}\n`,
    '0000000000 65535 f \n',
    ...offsets.slice(1).map(offset => `${String(offset).padStart(10, '0')} 00000 n \n`),
    `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`,
  ].join('')
  parts.push(ascii(xref))
  return new Blob(parts, {type: 'application/pdf'})
}

export const publicShareView = `
<div v-if="publicShareToken" class="public-share-page">
 <header class="public-share-header"><div class="brand"><span class="brand-mark small">Q</span><div><b>质量卫士</b><small>QUALITY GUARD · READ ONLY</small></div></div><span class="badge">安全只读分享</span></header>
 <main class="public-share-main">
  <div v-if="publicShareLoading" class="empty card"><h2>正在验证分享链接</h2><p>仅加载脱敏后的质量摘要。</p></div>
  <section v-else-if="publicError" class="card public-share-error"><span class="eyebrow red">LINK UNAVAILABLE</span><h1>无法查看此分享</h1><p>{{publicError}}</p><p class="footnote">错误、过期和撤销链接使用相同提示，不提供历史记录信息。</p></section>
  <template v-else-if="publicShare">
   <div class="page-heading"><div><span class="eyebrow green">PUBLIC QUALITY SUMMARY</span><h1>质量看板只读摘要</h1><p class="muted">任务 #{{publicShare.summary.task_id}} · {{STATUS[publicShare.summary.status]||publicShare.summary.status}} · 数据来源 {{publicShareSource(publicShare.summary.source)}}</p></div><span class="badge">链接有效期至 {{localTime(publicShare.expires_at)}}</span></div>
   <section class="card section"><div class="metric-grid public-metrics"><article v-for="[key,label] in metricDefinitions" class="card metric"><span>{{label}}</span><strong :class="{unknown:publicShare.summary.metrics[key]==null}">{{fmtQuality(publicShare.summary.metrics[key])}}</strong><small>缺失值保持未知，不显示为 0</small></article></div><div class="public-summary-grid"><div><span>四项等权均值</span><b>{{fmtQuality(publicShare.summary.quality_score)}}</b></div><div><span>检索有效样例</span><b>{{publicShare.summary.valid_counts.retrieval}} / {{publicShare.summary.valid_counts.sample}}</b></div><div><span>裁判有效样例</span><b>{{publicShare.summary.valid_counts.judge}} / {{publicShare.summary.valid_counts.sample}}</b></div><div><span>质量门禁</span><b>{{gateLabel(publicShare.summary.gate.status)}}</b></div></div><p class="footnote">本页不包含逐题问题、答案、上下文、引用、裁判理由、用户名、配置凭证或分享 token 哈希。</p></section>
   <section class="two-columns section-gap"><article class="card section"><h2>冻结版本</h2><p class="muted">{{publicShare.summary.dataset_version.label}}</p><code class="digest">{{publicShare.summary.dataset_version.digest}}</code></article><article class="card section"><h2>任务范围</h2><div v-if="publicShare.scope_details"><p>筛选范围共 {{publicShare.scope_details.task_count}} 个完整任务</p><dl class="public-dl"><dt>开始日期</dt><dd>{{publicShare.scope_details.filters.start||'不限'}}</dd><dt>结束日期</dt><dd>{{publicShare.scope_details.filters.end||'不限'}}</dd><dt>任务时间</dt><dd>{{publicShare.scope_details.first_task_at.slice(0,19)}} 至 {{publicShare.scope_details.last_task_at.slice(0,19)}}</dd></dl></div><p v-else>仅展示已选任务的固定摘要快照。</p></article></section>
   <p class="footnote public-generated">发布快照：{{localTime(publicShare.published_at)}}。分享创建时不保存 token 明文；过期或撤销后本页不可再读取。</p>
  </template>
 </main>
</div>`

export const dashboardR3Tools = `
<template v-if="page==='dashboard'&&dashPoint">
<section class="card section r3-dashboard-tools">
 <div class="section-heading"><div><h2>R3 导出与安全分享</h2><p class="muted">导出基于当前已应用的筛选结果；标题写入冻结版本、任务时间、数据来源与缺失状态。</p></div><div class="actions wrap"><button :disabled="busy" @click="exportDashboard('png')">导出看板 PNG</button><button class="primary" :disabled="busy" @click="exportDashboard('pdf')">导出看板 PDF</button><button v-if="executor" :disabled="busy" @click="openShare">创建只读分享</button></div></div>
 <p class="footnote">当前筛选：{{dashAppliedLabel}}。未知指标保留为“未知 / 未评分”，不参与雷达图，也不导出为 0。PDF 在本机由脱敏看板图像生成，不上传第三方服务。</p>
 <div v-if="executor" class="share-list"><div class="section-heading"><h3>任务 #{{dashPoint.task_id}} 的分享记录</h3><button class="link" @click="refreshShares">刷新</button></div><p v-if="!taskShares.length" class="muted">尚无分享记录。</p><div v-else class="table-wrap"><table><thead><tr><th>范围</th><th>创建时间</th><th>有效期至</th><th>状态</th><th>操作</th></tr></thead><tbody><tr v-for="item in taskShares"><td>{{item.scope==='task'?'任务摘要':'筛选看板'}}</td><td>{{localTime(item.created_at)}}</td><td>{{localTime(item.expires_at)}}</td><td><span class="badge" :class="'share-'+item.state">{{shareState(item.state)}}</span></td><td><button v-if="item.active" class="link danger" :disabled="busy" @click="revokeShare(item)">撤销</button><span v-else class="muted">不可读</span></td></tr></tbody></table></div></div>
</section>
</template>`

export const r3Pages = `
<template v-for="module in pendingModules" :key="module.key"><section v-if="page===module.key" class="card section pending-module" :data-module="module.key"><span class="eyebrow red">INTEGRATION PENDING</span><h1>{{module.title}}</h1><p>{{module.description}}</p><div class="pending-box"><b>待联调</b><p>尚未收到负责人 {{module.owner}} 的稳定路由、响应字段与验收边界。本页面不会显示推测值、示例配置或虚构的质量结论。</p><ul><li v-for="item in module.waiting"><span>{{item}}</span></li></ul></div><p class="footnote">联调完成后复用现有登录、角色、api() 请求封装和错误样式接入，不另建前端入口。</p></section></template>`

export const shareModals = `
<form v-if="modal==='share-create'&&dashPoint" @submit.prevent="submitShare">
 <span class="eyebrow green">READ-ONLY SHARE</span><h2>创建安全只读分享</h2>
 <p class="muted">共享当前筛选范围与所选任务 #{{dashPoint.task_id}} 的安全摘要；不共享逐题内容、回答、引用、配置或用户信息。</p>
 <label>有效时长（1—120 小时）<input v-model.number="shareForm.expires_hours" type="number" min="1" max="120" required></label>
 <p class="footnote">明文 token 只在创建成功后显示一次；数据库只保存 SHA-256 摘要。链接可随时撤销，过期或撤销后统一返回不可用。</p>
 <div class="actions"><button type="button" @click="closeShareModal" :disabled="busy">取消</button><button class="primary" :disabled="busy">生成一次性分享链接</button></div>
</form>
<div v-if="modal==='share-reveal'&&shareRevealed">
 <span class="eyebrow green">ONE-TIME TOKEN</span><h2>分享链接已创建</h2>
 <p class="alert success">token 明文仅显示这一次。关闭窗口或刷新后将无法再次取得，只可查看分享记录并撤销。</p>
 <label>只读链接<input :value="shareLink" readonly aria-label="一次性只读分享链接"></label>
 <div class="inline-form"><label>token 明文<input :value="shareRevealed.token" readonly aria-label="一次性分享 token"></label><button type="button" @click="copyShareLink">复制链接</button></div>
 <p class="footnote">有效期至 {{localTime(shareRevealed.expires_at)}}。链接可访问的字段仅限：任务状态与时间、四项指标及有效样本数、质量门禁状态、冻结版本摘要和筛选范围。</p>
 <div class="actions"><button class="primary" type="button" @click="closeShareModal">我已保存并关闭</button></div>
</div>`

export default {
  data: () => ({
    publicShareToken: '',
    publicShare: null,
    publicShareLoading: false,
    publicError: '',
    shares: [],
    shareForm: {expires_hours: 24},
    shareRevealed: null,
    shareLink: '',
    metricDefinitions: METRICS,
  }),
  computed: {
    taskShares() {
      if (!this.dashPoint) return []
      return this.shares.filter(item => item.evaluation_id === this.dashPoint.task_id)
    },
    dashAppliedLabel() {
      const filters = this.dashApplied || {}
      const dataset = this.datasets.find(item => item.id === Number(filters.dataset_id))
      const selected = this.dashPoint
      const parts = [
        dataset?.name || '全部数据集',
        filters.start ? `${filters.start} 起` : '',
        filters.end ? `${filters.end} 止` : '',
        selected ? `任务 #${selected.task_id}` : '',
        selected?.version?.label ? `版本 ${selected.version.label}` : '',
      ]
      return parts.filter(Boolean).join(' · ')
    },
  },
  watch: {
    modal(value) {
      if (!value && this.shareRevealed) this.clearRevealedShare()
    },
  },
  mounted() {
    const match = location.hash.match(/^#share=([A-Za-z0-9_-]+)$/)
    if (match) {
      this.publicShareToken = match[1]
      this.loadPublicShare()
    }
  },
  methods: {
    async loadPublicShare() {
      this.publicShareLoading = true
      this.publicError = ''
      try {
        const response = await fetch('/api/public/shares/' + encodeURIComponent(this.publicShareToken), {
          headers: {'Accept': 'application/json'},
          cache: 'no-store',
        })
        if (!response.ok) throw new Error('分享链接不存在、已过期或已撤销')
        this.publicShare = await response.json()
      } catch (error) {
        this.publicShare = null
        this.publicError = error.message || '分享链接不可用'
      } finally {
        this.publicShareLoading = false
      }
    },
    fmtQuality(value) {
      return percent(value)
    },
    localTime(value) {
      return utcLabel(value)
    },
    gateLabel(value) {
      return GATE_LABELS[value] || '待联调'
    },
    publicShareSource(value) {
      return value === 'fixture' ? '离线教学回放（不代表线上质量）' : value === 'http' ? 'HTTP 实际调用' : '未确认来源'
    },
    shareState(value) {
      return {active: '可读取', expired: '已过期', revoked: '已撤销'}[value] || value
    },
    async refreshShares() {
      await this.action(async () => {
        this.shares = await this.api('/shares')
      })
    },
    async loadShares() {
      this.shares = await this.api('/shares')
    },
    openShare() {
      if (!this.dashPoint || !this.executor) return
      this.clearRevealedShare()
      this.shareForm = {expires_hours: 24}
      this.modal = 'share-create'
    },
    async submitShare() {
      await this.action(async () => {
        const filters = {
          dataset_id: this.dashApplied.dataset_id === '' ? null : this.dashApplied.dataset_id,
          version_id: this.dashApplied.version_id === '' ? null : this.dashApplied.version_id,
          start: this.dashApplied.start || null,
          end: this.dashApplied.end || null,
          task_id: this.dashPoint.task_id,
          group_by: this.groupBy,
        }
        const created = await this.api('/shares', {
          method: 'POST',
          body: JSON.stringify({scope: 'dashboard', expires_hours: this.shareForm.expires_hours, filters}),
        })
        this.shareRevealed = created
        this.shareLink = location.origin + created.url
        this.modal = 'share-reveal'
        this.shares = await this.api('/shares')
      })
    },
    async copyShareLink() {
      try {
        await navigator.clipboard.writeText(this.shareLink)
        this.notice = '只读分享链接已复制'
      } catch {
        this.error = '浏览器未允许写入剪贴板；请手动复制当前链接'
      }
    },
    closeShareModal() {
      this.modal = ''
      this.clearRevealedShare()
    },
    clearRevealedShare() {
      this.shareRevealed = null
      this.shareLink = ''
    },
    async revokeShare(item) {
      await this.action(async () => {
        await this.api(`/shares/${item.id}/revoke`, {method: 'POST'})
        this.shares = await this.api('/shares')
        this.notice = '分享链接已撤销；原链接现不可读取'
      })
    },
    chartImage(ariaLabel) {
      const host = document.querySelector(`[aria-label="${ariaLabel}"]`)
      const chart = host && getInstanceByDom(host)
      return chart?.getDataURL({type: 'png', pixelRatio: 2, backgroundColor: '#ffffff'})
    },
    exportFilters() {
      return {
        dataset_id: this.dashApplied.dataset_id === '' ? null : this.dashApplied.dataset_id,
        version_id: this.dashApplied.version_id === '' ? null : this.dashApplied.version_id,
        start: this.dashApplied.start || null,
        end: this.dashApplied.end || null,
        task_id: this.dashPoint.task_id,
        group_by: this.groupBy,
      }
    },
    async exportDashboard(format) {
      await this.action(async () => {
        const snapshot = await this.api('/dashboard/export-snapshot', {
          method: 'POST',
          body: JSON.stringify({format, filters: this.exportFilters()}),
        })
        this.dashboard = snapshot.dashboard
        this.dashTaskId = snapshot.selected_task_id
        await this.$nextTick()
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
        const canvas = await this.drawExportCanvas(snapshot)
        const name = `quality-dashboard-${snapshot.selected_task_id}-${snapshot.generated_at.slice(0, 19).replace(/[:T]/g, '-')}`
        if (format === 'png') {
          const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'))
          this.saveBlob(blob, `${name}.png`)
        } else {
          this.saveBlob(canvasPdf(canvas), `${name}.pdf`)
        }
        this.notice = `已生成看板 ${format.toUpperCase()}；筛选范围与版本标识已写入，导出操作已进入审计`
      })
    },
    saveBlob(blob, filename) {
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = filename
      anchor.click()
      setTimeout(() => URL.revokeObjectURL(url), 1500)
    },
    async drawExportCanvas(snapshot) {
      const canvas = document.createElement('canvas')
      canvas.width = 1600
      canvas.height = 1460
      const context = canvas.getContext('2d')
      context.fillStyle = '#ffffff'
      context.fillRect(0, 0, canvas.width, canvas.height)
      context.fillStyle = '#254f40'
      context.fillRect(0, 0, canvas.width, 14)
      context.fillStyle = '#17392f'
      context.font = '700 44px "Microsoft YaHei", sans-serif'
      context.fillText('质量卫士 R3 · 质量看板快照', 64, 72)
      context.fillStyle = '#66766e'
      context.font = '22px "Microsoft YaHei", sans-serif'
      context.fillText(`生成时间：${utcLabel(snapshot.generated_at)}`, 66, 112)
      const filters = snapshot.filters
      const selected = snapshot.dashboard.points.find(point => point.task_id === snapshot.selected_task_id)
      const version = selected.version?.label || (selected.version?.id ? `版本 #${selected.version.id}` : '未归档快照')
      context.fillText(`筛选范围：${selected.dataset_name} · ${filters.start || '不限'} 至 ${filters.end || '不限'} · ${snapshot.dashboard.points.length} 个完整任务`, 66, 146)
      context.fillText(`所选任务：#${selected.task_id} · ${version} · 数据来源：${selected.source === 'fixture' ? '离线教学回放（不代表线上质量）' : 'HTTP 实际调用'}`, 66, 180)

      const metricWidth = 356
      METRICS.forEach(([key, label], index) => {
        const x = 64 + index * (metricWidth + 16)
        context.fillStyle = '#f5f8f2'
        roundedRect(context, x, 214, metricWidth, 144, 18)
        context.fillStyle = '#6a7c71'
        context.font = '20px "Microsoft YaHei", sans-serif'
        context.fillText(label, x + 24, 252)
        const value = selected.summary[key]
        context.fillStyle = value == null ? '#a16f55' : '#285f49'
        context.font = value == null ? '600 27px "Microsoft YaHei", sans-serif' : '700 42px "Microsoft YaHei", sans-serif'
        context.fillText(percent(value), x + 24, 316)
      })
      context.fillStyle = '#eef5ef'
      roundedRect(context, 64, 382, 1472, 92, 18)
      context.fillStyle = '#5b6f64'
      context.font = '20px "Microsoft YaHei", sans-serif'
      context.fillText('四项等权均值（全部有效时计算）', 88, 416)
      context.fillStyle = '#214f3f'
      context.font = '700 30px "Microsoft YaHei", sans-serif'
      context.fillText(percent(selected.quality_score), 88, 454)
      context.fillStyle = '#5b6f64'
      context.font = '20px "Microsoft YaHei", sans-serif'
      context.fillText(`有效样本：检索 ${selected.summary.scored_count || 0} / ${selected.summary.count} · 裁判 ${selected.summary.judge_scored_count || 0} / ${selected.summary.count}`, 470, 431)
      const gateStatus = selected.gate?.status || selected.gate_status || 'disabled'
      context.fillText(`质量门禁：${GATE_LABELS[gateStatus] || gateStatus}`, 470, 462)

      async function chartCard(title, source, x, y, width, height, placeholder) {
        context.fillStyle = '#fbfcf9'
        roundedRect(context, x, y, width, height, 18)
        context.fillStyle = '#263f35'
        context.font = '700 23px "Microsoft YaHei", sans-serif'
        context.fillText(title, x + 24, y + 38)
        if (source) {
          try {
            const image = await loadImage(source)
            context.drawImage(image, x + 18, y + 56, width - 36, height - 72)
            return
          } catch {
            // Fall through to the explicit missing-state placeholder.
          }
        }
        context.fillStyle = '#a16f55'
        context.font = '600 24px "Microsoft YaHei", sans-serif'
        wrappedText(context, placeholder, x + 32, y + 118, width - 64, 36, 5)
      }

      await chartCard('四项质量指标', this.chartImage('四项质量指标雷达图'), 64, 506, 720, 410, '四项指标尚未全部取得有效分数，未绘制雷达图；未知 / 未评分不按 0 处理。')
      await chartCard('场景 / 参数分组对比', this.chartImage('场景指标对比柱状图'), 808, 506, 728, 410, '当前筛选没有可绘制的分组数据。')
      await chartCard('同口径历史趋势', this.chartImage('同口径历史评测趋势折线图'), 64, 940, 1472, 408, '当前筛选没有同口径历史点。')

      context.fillStyle = '#64766d'
      context.font = '18px "Microsoft YaHei", sans-serif'
      context.fillText('指标说明：Recall / Precision 依据首轮 retrieved；Faithfulness / Relevancy 依据最终上下文和答复。', 66, 1388)
      context.fillText('未知 / 未评分保留为空，不按 0 绘制，不进入雷达图或等效均值。门禁状态取任务冻结快照。', 66, 1422)
      return canvas
    },
  },
}
