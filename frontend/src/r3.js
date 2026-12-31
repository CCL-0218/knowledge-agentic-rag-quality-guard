const WEEKDAYS = {0:'周一',1:'周二',2:'周三',3:'周四',4:'周五',5:'周六',6:'周日'}
const R3_KINDS = {
  regression_completed:'回归完成',
  regression_completed_with_errors:'完成 · 有异常',
  regression_failed:'执行失败',
  regression_interrupted:'已中断',
  gate_status_changed:'门禁变化',
  schedule_paused:'计划暂停'
}
const SCHEDULE_STATUS = {queued:'等待执行',running:'评测中',completed:'已完成',completed_with_errors:'完成 · 有异常',failed:'执行失败',interrupted:'已中断'}
const TASK_STATUS = {queued:'等待执行',running:'评测中',completed:'已完成',completed_with_errors:'完成 · 有异常',failed:'执行失败',interrupted:'已中断'}
const freshSchedule = () => ({
  name:'',dataset_id:null,version_id:null,frequency:'daily',day_of_week:1,hour:3,minute:0,enabled:true,
  top_k:5,rerank_enabled:true,brain_version:'',index_revision:'',chunk_size:null,chunk_size_unit:'unknown',
  judge_enabled:false,acknowledge_fixture:false
})

export default {
 data:()=>({schedules:[],scheduleVersions:[],scheduleForm:freshSchedule(),notifications:[],notificationFilter:'all',unreadCount:0,R3_KINDS,WEEKDAYS,SCHEDULE_STATUS}),
 methods:{
  utc(value){return value?value.slice(0,19).replace('T',' ')+' UTC':'—'},
  pad2(value){return String(value??0).padStart(2,'0')},
  scheduleText(s){return s.frequency==='weekly'?`每周${WEEKDAYS[s.day_of_week]||''} ${this.pad2(s.hour)}:${this.pad2(s.minute)} UTC`:`每日 ${this.pad2(s.hour)}:${this.pad2(s.minute)} UTC`},
  async loadSchedules(){this.schedules=await this.api('/schedules')},
  async loadScheduleVersions(id){this.scheduleVersions=id?await this.api(`/datasets/${id}/versions`):[]},
  async openScheduleForm(){
    if(!this.datasets.length){this.error='请先创建数据集并冻结版本';return}
    this.scheduleForm=freshSchedule();
    const dataset=this.selected||this.datasets[0];
    this.scheduleForm.dataset_id=dataset.id;
    this.scheduleForm.index_revision=dataset.corpus_revision||'';
    await this.action(async()=>{await this.loadScheduleVersions(dataset.id);this.scheduleForm.version_id=this.scheduleVersions[0]?.id||null;this.modal='schedule'})
  },
  async scheduleDatasetChanged(){
    const dataset=this.datasets.find(item=>item.id===this.scheduleForm.dataset_id);
    this.scheduleForm.version_id=null;
    this.scheduleForm.index_revision=dataset?.corpus_revision||'';
    await this.action(()=>this.loadScheduleVersions(this.scheduleForm.dataset_id))
  },
  async submitSchedule(){
    await this.action(async()=>{
      if(!this.scheduleForm.version_id)throw Error('请选择明确的冻结版本；定时回归不会自动冻结当前草稿')
      const body={...this.scheduleForm,day_of_week:this.scheduleForm.frequency==='weekly'?this.scheduleForm.day_of_week:null}
      body.chunk_size=body.chunk_size||null
      delete body.id
      const saved=await this.api('/schedules',{method:'POST',body:JSON.stringify(body)})
      this.modal=''
      this.schedules=await this.api('/schedules')
      this.notice=`回归计划已创建，下次执行 ${this.utc(saved.next_run_at)}`
    })
  },
  async toggleSchedule(schedule){
    await this.action(async()=>{
      const saved=await this.api(`/schedules/${schedule.id}`,{method:'PATCH',body:JSON.stringify({enabled:!schedule.enabled})})
      this.schedules=await this.api('/schedules')
      this.notice=saved.enabled?'回归计划已启用':'回归计划已停用'
    })
  },
  async runScheduleNow(schedule){
    await this.action(async()=>{
      const result=await this.api(`/schedules/${schedule.id}/run-now`,{method:'POST'})
      this.schedules=await this.api('/schedules')
      this.page='tasks'
      this.tasks=await this.api('/evaluations')
      await this.openTask(result.task_id)
      this.notice=`已创建回归任务 #${result.task_id}，完成后将在站内通知中提示`
    })
  },
  async openScheduleTask(schedule){if(!schedule.last_task_id)return;this.page='tasks';await this.openTask(schedule.last_task_id)},
  async loadNotificationSummary(){const result=await this.api('/notifications/unread-count');this.unreadCount=result.unread_count||0},
  async loadNotifications(){
    const query=this.notificationFilter==='unread'?'?unread_only=true':''
    const [items,summary]=await Promise.all([this.api('/notifications'+query),this.api('/notifications/unread-count')])
    this.notifications=items;this.unreadCount=summary.unread_count||0
  },
  async refreshNotifications(){await this.action(()=>this.loadNotifications())},
  async readNotification(item){
    await this.action(async()=>{
      await this.api(`/notifications/${item.id}/read`,{method:'POST'})
      await this.loadNotifications()
      this.notice='通知已标记为已读'
    })
  },
  async readAllNotifications(){
    await this.action(async()=>{
      await this.api('/notifications/read-all',{method:'POST'})
      await this.loadNotifications()
      this.notice='全部通知已标记为已读'
    })
  },
  notificationSummary(item){
    const payload=item.payload||{},metrics=payload.metrics||{},parts=[]
    if(payload.schedule_id)parts.push(`计划 #${payload.schedule_id}`)
    if(payload.task_id)parts.push(`任务 #${payload.task_id}`)
    if(payload.status)parts.push(`状态 ${TASK_STATUS[payload.status]||payload.status}`)
    if(payload.previous_gate_status||payload.gate_status)parts.push(`门禁 ${payload.previous_gate_status||'待联调'} → ${payload.gate_status}`)
    else if(payload.status)parts.push('门禁状态 待联调')
    if(metrics.count!=null)parts.push(`样本 ${metrics.count}`)
    if(metrics.fault_count)parts.push(`故障 ${metrics.fault_count}`)
    if(payload.reason)parts.push(payload.reason)
    return parts.join(' · ')
  }
 }
}

export const schedulesView=`
<template v-if="page==='schedules'"><section class="card section"><div class="section-heading"><div><h2>定时回归计划</h2><p class="muted">固定冻结版本、参数、裁判与数据来源快照，按 UTC 每日或每周执行；同一计划时间窗口只生成一个任务。</p></div><button @click="navigate('schedules')">刷新列表</button></div><p class="footnote">真实知识库范围、索引版本与裁判配置须由跨组联调确认后再填写；定时任务复用既有评测流程，不另算指标。当前调度器仅支持单进程部署。</p><div v-if="!schedules.length" class="empty"><span class="empty-icon">↻</span><h2>还没有回归计划</h2><p>先冻结数据集版本，再创建每日或每周 UTC 计划。</p></div><div v-else class="table-wrap"><table><thead><tr><th>计划</th><th>冻结版本</th><th>UTC 周期</th><th>状态</th><th>最近 / 下一次</th><th>最近任务</th><th>操作</th></tr></thead><tbody><tr v-for="s in schedules" :key="s.id"><td><b>{{s.name}}</b><br><small class="muted">#{{s.id}} · {{s.dataset_name}} · 创建人 {{s.created_by}}</small></td><td>{{s.version_label}}<br><small class="muted">{{s.version_digest.slice(0,12)}} · {{s.case_count}} 题</small></td><td>{{scheduleText(s)}}<br><small class="muted">K={{s.parameters.top_k}} · 重排{{s.parameters.rerank_enabled?'开':'关'}} · 裁判{{s.judge.enabled?'启用':'未启用'}}</small></td><td><span class="badge" :class="s.enabled?'completed':'failed'">{{s.enabled?'已启用':'已停用'}}</span><p v-if="s.disabled_reason" class="footnote">{{s.disabled_reason}}</p></td><td><small>上次：{{utc(s.last_run_at)}}</small><br><small>下次：{{utc(s.next_run_at)}}</small></td><td><span v-if="s.last_task_id">#{{s.last_task_id}}<br><small class="muted">{{SCHEDULE_STATUS[s.last_status]||s.last_status||'—'}}</small></span><span v-else class="muted">尚无</span></td><td class="nowrap"><button v-if="executor" @click="toggleSchedule(s)">{{s.enabled?'停用':'启用'}}</button><button v-if="executor&&s.enabled" @click="runScheduleNow(s)">立即运行</button><button v-if="s.last_task_id" class="link" @click="openScheduleTask(s)">查看任务 →</button></td></tr></tbody></table></div></section></template>`

export const notificationsView=`
<template v-if="page==='notifications'"><section class="card section"><div class="section-heading"><div><h2>站内通知 <small v-if="unreadCount">{{unreadCount}} 条未读</small></h2><p class="muted">列表只返回当前账号的收件箱；通知只含任务编号、最小汇总与门禁状态，不含题目原文、回答或凭证。</p></div><div class="actions"><select v-model="notificationFilter" aria-label="通知筛选" @change="refreshNotifications"><option value="all">全部通知</option><option value="unread">仅未读</option></select><button :disabled="busy||!unreadCount" @click="readAllNotifications">全部标为已读</button></div></div><div v-if="!notifications.length" class="empty"><span class="empty-icon">✉</span><h2>暂时没有通知</h2><p>定时回归完成、有异常、失败或门禁状态变化时会出现在这里。</p></div><div v-else class="notification-list"><article v-for="n in notifications" :key="n.id" class="notification-item" :class="{unread:!n.read}"><div class="notification-heading"><span class="badge">{{R3_KINDS[n.kind]||n.kind}}</span><b>{{n.title}}</b></div><p>{{notificationSummary(n)}}</p><small class="muted">{{utc(n.created_at)}} · {{n.read?'已读':'未读'}}</small><div v-if="!n.read" class="actions"><button @click="readNotification(n)">标记已读</button></div></article></div></section></template>`

export const r3Modals=`
<form v-if="modal==='schedule'" @submit.prevent="submitSchedule"><span class="eyebrow green">REGRESSION SCHEDULE</span><h2>新建定时回归计划</h2><p class="muted">计划创建时固定冻结版本、参数和裁判快照；之后修改草稿或服务配置不会改变已有计划。所有时间均为 UTC。</p><label>计划名称<input v-model="scheduleForm.name" maxlength="120" required placeholder="例如 每日基线回归"></label><div class="form-grid"><label>数据集<select v-model="scheduleForm.dataset_id" @change="scheduleDatasetChanged" required><option v-for="ds in datasets" :value="ds.id">{{ds.name}}（{{ds.case_count}} 题）</option></select></label><label>冻结版本<select v-model="scheduleForm.version_id" required><option :value="null">请选择明确的冻结版本</option><option v-for="v in scheduleVersions" :value="v.id">{{v.label}} · {{v.case_count}} 题 · {{v.digest.slice(0,8)}}</option></select></label></div><p v-if="!scheduleVersions.length" class="alert error">当前数据集没有冻结版本；请先返回数据集冻结版本，定时计划不会自动冻结草稿。</p><div class="form-grid"><label>执行周期<select v-model="scheduleForm.frequency"><option value="daily">每日</option><option value="weekly">每周</option></select></label><label v-if="scheduleForm.frequency==='weekly'">星期<select v-model.number="scheduleForm.day_of_week"><option v-for="(label,key) in WEEKDAYS" :value="Number(key)">{{label}}</option></select></label><label>小时（UTC）<input v-model.number="scheduleForm.hour" type="number" min="0" max="23" required></label><label>分钟（UTC）<input v-model.number="scheduleForm.minute" type="number" min="0" max="59" required></label></div><div class="form-grid"><label>top-k<input v-model.number="scheduleForm.top_k" type="number" min="1" max="20" required></label><label>重排序<select v-model="scheduleForm.rerank_enabled"><option :value="true">开启</option><option :value="false">关闭</option></select></label></div><label>问答大脑版本<input v-model="scheduleForm.brain_version" required placeholder="填写跨组联调确认的版本，不使用示例值"></label><label>实际索引版本<input v-model="scheduleForm.index_revision" required placeholder="填写已确认的真实索引版本，不会自动重建索引"></label><div class="form-grid"><label>现有 chunk 大小（可选）<input v-model.number="scheduleForm.chunk_size" @change="scheduleForm.chunk_size=scheduleForm.chunk_size||null" type="number" min="1"></label><label>长度单位<select v-model="scheduleForm.chunk_size_unit"><option value="unknown">未声明</option><option value="characters">字符</option><option value="tokens">Token</option></select></label></div><p class="footnote">填写 chunk_size 还必须提供服务方确认的独立索引绑定和全题 UUID 金标映射；当前表单未采集映射，联调材料不全时请留空。</p><label class="check"><input v-model="scheduleForm.judge_enabled" type="checkbox" :disabled="!judgeConfig?.enabled">使用已保存的 LLM 裁判快照</label><p v-if="!judgeConfig?.enabled" class="footnote">裁判配置尚未启用；计划将只运行检索评测，生成指标保持未评分。门禁状态按负责人 3 的集成结果展示，当前为待联调。</p><label class="check"><input v-model="scheduleForm.enabled" type="checkbox">创建后立即启用</label><label v-if="config?.mode==='fixture'" class="check"><input v-model="scheduleForm.acknowledge_fixture" type="checkbox" required>我确认这是离线教学回放，不代表线上质量。</label><div class="actions"><button type="button" @click="modal=''" :disabled="busy">取消</button><button class="primary" :disabled="busy||!scheduleVersions.length">{{busy?'正在创建…':'创建回归计划'}}</button></div></form>`
