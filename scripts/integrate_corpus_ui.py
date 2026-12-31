"""Scoped UI integration for source-only benchmarks and original evidence."""
from pathlib import Path
root = Path(__file__).resolve().parents[1]
p = root/'frontend/src/release2.js'
s = p.read_text(encoding='utf8')
anchor = '  async loadVersions(id)'
methods = '''  async loadBusinessCorpus(){await this.action(async()=>{const r=await this.api('/corpora/guanglian-v1/load',{method:'POST'});this.datasets=await this.api('/datasets');this.selected=this.datasets.find(d=>d.id===r.dataset_id);this.cases=await this.api(`/datasets/${r.dataset_id}/cases`);await this.loadVersions(r.dataset_id);this.notice='已载入64题业务资料草稿；请先核对原文，再对齐第一组实际片段。尚未生成模型评测结果。'})},
  async downloadBusinessCorpus(kind){await this.action(()=>this.portableDownload('/corpora/guanglian-v1/download/'+kind,{ingestion:'guanglian-knowledge-ingestion.zip',mapping:'reference-mapping-template.csv','cases-json':'guanglian-cases.json','cases-csv':'guanglian-cases.csv'}[kind]))},
'''
if 'async loadBusinessCorpus()' not in s:
    assert anchor in s
    s = s.replace(anchor, methods + anchor, 1)
anchor = '<div class="release-tools">'
panel = '''<section v-if="selected.source_corpus_id==='guanglian-v1'" class="subpanel"><h3>files.rar 业务验收资料</h3><p>11份原始业务文档，64题四场景；当前草稿待对齐 {{selected.pending_reference_count||0}} 题。原文定位不是检索片段 ID，不会生成预设答案或评分。</p><div class="actions wrap"><button @click="downloadBusinessCorpus('ingestion')">下载第一组入库资料</button><button @click="downloadBusinessCorpus('mapping')">下载证据对齐表</button></div><p class="footnote">修改/补齐真实片段后，将每题证据状态设为“已对齐真实片段”，再冻结新版本。拒答题也需确认实际知识库覆盖范围。入库别名可在数据集“编辑”中更新。</p></section>'''
if 'files.rar 业务验收资料' not in s:
    s=s.replace(anchor,panel+anchor,1)
p.write_text(s,encoding='utf8')
p=root/'frontend/src/main.js'
s=p.read_text(encoding='utf8')
anchor='<button @click="loadR2Demo"'
if '载入业务资料标准题集' not in s:
    assert anchor in s
    s=s.replace(anchor,'<button @click="loadBusinessCorpus" :disabled="busy">载入业务资料标准题集（64题）</button>'+anchor,1)
anchor='<td><span v-for="r in c.references"'
if "c.reference_status==='source_only'" not in s:
    assert anchor in s
    s=s.replace(anchor,'''<td><span v-if="c.reference_status==='source_only'" class="badge">待对齐真实片段 · 原文依据 {{c.source_evidence?.length||0}} 条</span><span v-for="r in c.references"''',1)
    s=s.replace('v-if="!c.references.length" class="muted">无依据拒答','v-if="!c.references.length&&c.reference_status!==\'source_only\'" class="muted">无依据拒答',1)
anchor='<h3>参考证据 <small>'
source_panel='''<section v-if="caseForm.source_corpus_id" class="subpanel"><h3>原文依据与对齐状态</h3><label>证据状态<select v-model="caseForm.reference_status"><option value="source_only">待对齐（仅原文定位，暂不评分）</option><option value="mapped">已对齐真实片段</option></select></label><p class="footnote">待对齐时保留原文出处；完成对齐需填写第一组实际文档和子块 UUID。拒答题需核对实际知识库不含答案后确认。</p><article v-for="e in caseForm.source_evidence" class="subpanel"><b>{{e.source_file}} · {{e.source_version}}</b><p>{{e.location}}</p><p>{{e.quote}}</p><small class="muted">原文定位：{{e.evidence_id}}（不是 chunk ID）</small></article><p v-if="!caseForm.source_evidence?.length" class="footnote">本题为资料范围内的拒答题，没有人为指定相关片段；需要对完整知识库覆盖范围复核。</p></section>'''
if '原文依据与对齐状态' not in s:
    assert anchor in s
    s=s.replace(anchor,source_panel+anchor,1)
anchor='<h3>最后一轮生成上下文</h3>'
source_result='''<section v-if="detail.case.source_evidence?.length" class="subpanel"><h3>标准原文依据</h3><article v-for="e in detail.case.source_evidence"><b>{{e.source_file}} · {{e.location}}</b><p>{{e.quote}}</p></article></section>'''
if '标准原文依据' not in s:
    s=s.replace(anchor,source_result+anchor,1)
p.write_text(s,encoding='utf8')
print('Business corpus UI integrated')
