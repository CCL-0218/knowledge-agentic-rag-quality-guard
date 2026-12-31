"""Apply checked, scoped integrations to the existing R1 Vue workspace."""
from pathlib import Path

p = Path(__file__).resolve().parents[1] / "frontend/src/main.js"
s = p.read_text(encoding="utf-8-sig")
if "mixins:[release2]" in s:
    raise SystemExit("R2 UI already integrated")
def change(old, new):
    global s
    if old not in s:
        raise SystemExit("Missing integration anchor: " + old[:100])
    s = s.replace(old, new)

change("import './style.css'", "import './style.css'\nimport release2, {datasetTools,judgeView,badCasesView,dashboardView,r2Modals,resultJudgeView} from './release2.js'\nimport './release2.css'")
change("createApp({", "createApp({\n mixins:[release2],")
change("taskForm:{dataset_id:null,", "taskForm:{dataset_id:null,version_id:null,judge_enabled:false,")
change("title(){return {datasets:", "title(){return {dashboard:'质量看板',datasets:")
change("this.config.api_key=null}else this.page='tasks';", "this.config.api_key=null;await this.loadJudge()}else this.page='dashboard';")
change("this.tasks=await this.api('/evaluations');},", "this.tasks=await this.api('/evaluations');await this.loadDashboard();},")
change("if(page==='tasks')this.tasks", "if(page==='dashboard')await this.loadDashboard();if(page==='tasks')this.tasks")
change("this.lastTest=await this.api('/config/last-test')", "this.lastTest=await this.api('/config/last-test');await this.loadJudge()")
change("this.cases=await this.api(`/datasets/${ds.id}/cases`)", "this.cases=await this.api(`/datasets/${ds.id}/cases`);await this.loadVersions(ds.id)")
change("this.modal='case'},", "this.historyText=JSON.stringify(this.caseForm.history||[],null,2);this.modal='case'},")
change("const {id,...body}=this.caseForm;body.reference_chunk_ids", "const {id,...body}=this.caseForm;try{body.history=JSON.parse(this.historyText||'[]')}catch{throw Error('对话历史必须为合法 JSON 数组')}body.reference_chunk_ids")
old="newTask(ds=null){this.taskForm.dataset_id=ds?.id||this.selected?.id||this.datasets[0]?.id;this.taskForm.index_revision=ds?.corpus_revision||this.selected?.corpus_revision||'';this.taskForm.acknowledge_fixture=false;this.modal='task'},"
new="async newTask(ds=null){await this.action(async()=>{this.taskForm.dataset_id=ds?.id||this.selected?.id||this.datasets[0]?.id;this.taskForm.index_revision=ds?.corpus_revision||this.selected?.corpus_revision||'';this.taskForm.acknowledge_fixture=false;await this.loadVersions(this.taskForm.dataset_id);this.taskForm.version_id=this.versions[0]?.id||null;this.taskForm.judge_enabled=false;this.modal='task'})},"
change(old,new)
change("this.results=await this.api(`/evaluations/${id}/results`);", "this.results=await this.api(`/evaluations/${id}/results`);await this.loadBadCases();")
change("<nav><button v-if=", "<nav><button :class=\"{active:page==='dashboard'}\" @click=\"navigate('dashboard')\"><i>◈</i>质量看板</button><button v-if=")
change("RELEASE 01", "RELEASE 02")
change("Release 1", "Release 2")
change("<b>评估闭环</b>", "<b>质量分析</b>")
change("R1 · 检索评估", "R2 · 质量分析")
change("{{{datasets:'组织", "{{{dashboard:'用可追溯的四项指标，分析不同场景的质量表现。',datasets:'组织")
change("<template v-if=\"page==='datasets'\">", "${dashboardView}\n<template v-if=\"page==='datasets'\"><div v-if=\"admin\" class=\"actions section-gap\"><button @click=\"loadR2Demo\" :disabled=\"busy||config?.mode!=='fixture'\">加载 R2 多场景教学验证集</button></div>")
change("</div><div class=\"scene-tags\"><span v-for=", "</div>${datasetTools}<div class=\"scene-tags\"><span v-for=")
change("<article class=\"card metric disabled\"><span>Faithfulness</span><strong>—</strong><small>第二迭代启用</small></article>", "<article class=\"card metric\"><span>Faithfulness</span><strong>{{fmt(summary.faithfulness)}}</strong><small>裁判有效 {{summary.judge_scored_count||0}} 题</small></article>")
change("<article class=\"card metric disabled\"><span>Relevancy</span><strong>—</strong><small>第二迭代启用</small></article>", "<article class=\"card metric\"><span>Relevancy</span><strong>{{fmt(summary.relevancy)}}</strong><small>未知不计零分</small></article>")
change("<section class=\"card section\"><h2>场景分组</h2>", "${badCasesView}<section class=\"card section\"><h2>场景分组</h2>")
change("@click=\"detail=r;modal='result'\"", "@click=\"inspectResult(r)\"")
change("<template v-if=\"page==='users'\">", "${judgeView}<template v-if=\"page==='users'\">")
change("['case','result'].includes(modal)", "['case','result','import','version'].includes(modal)")
change("<form v-if=\"modal==='dataset'\"", "${r2Modals}<form v-if=\"modal==='dataset'\"")
change("<label>标准答案<textarea v-model=\"caseForm.ground_truth\"", "<label v-if=\"caseForm.scenario==='coreference'\">完整对话上下文（JSON 数组）<textarea v-model=\"historyText\" placeholder='[{\"role\":\"user\",\"content\":\"前一问\"}]'></textarea></label><label>标注依据<textarea v-model=\"caseForm.rationale\" placeholder=\"说明多跳证据关系、指代对象或拒答依据\"></textarea></label><label>标准答案<textarea v-model=\"caseForm.ground_truth\"")
change("<select v-model=\"taskForm.dataset_id\" required>", "<select v-model=\"taskForm.dataset_id\" @change=\"taskForm.version_id=null;loadVersions(taskForm.dataset_id)\" required>")
change("<div class=\"form-grid\"><label>top-k", "<label>冻结数据集版本<select v-model=\"taskForm.version_id\"><option :value=\"null\">提交时自动冻结当前草稿</option><option v-for=\"v in versions\" :value=\"v.id\">{{v.label}} · {{v.case_count}} 题</option></select></label><label class=\"check\"><input v-model=\"taskForm.judge_enabled\" type=\"checkbox\" :disabled=\"!judgeConfig?.enabled\">使用已保存的 LLM 裁判配置</label><p v-if=\"!judgeConfig?.enabled\" class=\"footnote\">尚未启用裁判，可先运行检索评测；生成指标保持未评分。</p><div class=\"form-grid\"><label>top-k")
change("LLM 裁判于第二迭代启用。", "启用裁判时模型、提示词与参数会一并冻结。")
change("<h3>最后一轮生成上下文</h3>", "${resultJudgeView}<h3>最后一轮生成上下文</h3>")
p.write_text(s,encoding="utf8")
print("R2 components integrated into existing workspace")
