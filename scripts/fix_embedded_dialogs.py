"""One-time source upgrade: replace native dialogs with in-page forms."""
from pathlib import Path

root = Path(__file__).resolve().parents[1]
p = root / "frontend/src/release2.js"
s = p.read_text(encoding="utf8")
old = "data:()=>({versions:[]"
new = "data:()=>({freezeForm:{dataset_id:null,dataset_name:'',label:''},pendingDelete:null,versions:[]"
if old in s:
    s = s.replace(old, new, 1)
anchor = "export const r2Modals=`"
modals = '''
<form v-if="modal==='freeze'" @submit.prevent="submitFreeze"><span class="eyebrow green">FREEZE DATASET</span><h2>冻结数据集版本</h2><p class="muted">{{freezeForm.dataset_name}}：将当前问题、标准答案与证据保存为只读版本。后续编辑草稿不会改变此版本。</p><label>版本名称<input v-model="freezeForm.label" maxlength="100" placeholder="例如 v1-验收集；留空自动命名"></label><div class="actions"><button type="button" @click="modal=''" :disabled="busy">取消</button><button class="primary" :disabled="busy">{{busy?'正在冻结…':'确认冻结'}}</button></div></form>
<form v-if="modal==='delete'&&pendingDelete" @submit.prevent="confirmDeletion"><span class="eyebrow green">CONFIRM DELETION</span><h2>{{pendingDelete.kind==='dataset'?'删除数据集':'删除样例'}}</h2><p>确定删除「{{pendingDelete.name}}」{{pendingDelete.kind==='dataset'?'及其中的样例':''}}？</p><p class="footnote">{{pendingDelete.kind==='dataset'?'关联 '+pendingDelete.task_count+' 个评测任务；':''}}历史任务、快照与报告将保留。此操作不会更改已冻结版本。</p><div class="actions"><button type="button" @click="modal='';pendingDelete=null" :disabled="busy">取消</button><button class="primary" :disabled="busy">{{busy?'正在删除…':'确认删除'}}</button></div></form>
'''
if 'v-if="modal===\'freeze\'"' not in s:
    assert anchor in s
    s = s.replace(anchor, anchor + modals, 1)
p.write_text(s, encoding="utf8")
p = root / "frontend/src/main.js"
lines = p.read_text(encoding="utf8").splitlines()
for i, line in enumerate(lines):
    if line.strip().startswith("async deleteDataset("):
        lines[i] = "  deleteDataset(ds){this.error='';this.pendingDelete={kind:'dataset',id:ds.id,name:ds.name,task_count:ds.task_count};this.modal='delete'},"
    elif line.strip().startswith("async deleteCase("):
        lines[i] = "  deleteCase(c){this.error='';this.pendingDelete={kind:'case',id:c.id,dataset_id:this.selected.id,name:c.question};this.modal='delete'},"
p.write_text("\n".join(lines) + "\n", encoding="utf8")
p = root / "frontend/browser-r2-smoke.mjs"
s = p.read_text(encoding="utf-8-sig")
s = s.replace("page.once('dialog',d=>d.accept('R2-browser-v1'));await page.getByRole('button',{name:'冻结数据集版本',exact:true}).click();", "await page.getByRole('button',{name:'冻结数据集版本',exact:true}).click();await page.getByLabel('版本名称',{exact:true}).fill('R2-browser-v1');await page.getByRole('button',{name:'确认冻结',exact:true}).click();")
p.write_text(s, encoding="utf8")
p = root / "frontend/browser-smoke.mjs"
s = p.read_text(encoding="utf-8-sig")
s = s.replace(" page.once('dialog',d=>d.accept())\n", "")
needle = ".getByRole('button',{name:'删除',exact:true}).click()"
s = s.replace(needle, needle + "\n await page.getByRole('button',{name:'确认删除',exact:true}).click()", 1)
p.write_text(s, encoding="utf8")
print("Native prompt/confirm replaced; browser regression flows updated.")
