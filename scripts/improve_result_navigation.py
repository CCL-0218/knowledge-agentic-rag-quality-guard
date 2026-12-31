"""Make existing refusal and human-review functionality discoverable."""
from pathlib import Path
root=Path(__file__).resolve().parents[1]

def replace(path, before, after):
    p=root/path
    text=p.read_text(encoding='utf8')
    if after in text:
        return
    assert text.count(before)==1,(path,before,text.count(before))
    p.write_text(text.replace(before,after),encoding='utf8')

replace('frontend/src/studio.js',"{overview:'质量结论',results:'逐题证据',issues:'问题清单'}", "{overview:'质量结论',refusal:'边界拒答',review:'人工复核',results:'逐题证据',issues:'问题清单'}")
replace('frontend/src/studio.js','@click="resultTab=key"','@click="selectResultTab(key)"')
replace('frontend/src/studio.js',"<template v-if=\"resultTab==='overview'\">${gatePanel}","<template v-if=\"resultTab==='overview'\">${gatePanel}${precisionPanel}")
replace('frontend/src/studio.js',"<template v-if=\"resultTab==='issues'\">${badCasesView}","${refusalPanel}${taskHumanReviewPanel}<template v-if=\"resultTab==='issues'\">${badCasesView}")
replace('frontend/src/studio.js',"precision:'检索精确率'","precision:'检索精确率 P@k'")
replace('frontend/src/studio.js',"precision:'观察指标 · 受 top-k 与金标数量影响'","precision:'命中金标数 ÷ top-k；算法说明见下方'")
replace('frontend/src/studio.js',"async openStudioTask(id){this.resultTab='overview';", "async openStudioTask(id){this.humanReview=null;this.resultTab='overview';")
replace('frontend/src/release2.js','export const humanReviewView=`<section v-if="humanReview" class="subpanel">','export const humanReviewView=`<section id="human-review-panel" v-if="humanReview" class="subpanel">')
replace('frontend/src/gate.js','<h2>质量门禁 · {{ gateTitle(task.gate) }}</h2>','<h2>质量门禁 · {{ gateTitle(task.gate) }}</h2><button class="link" @click="openTaskReview">进入独立人工复核 →</button>')
p=root/'frontend/src/studio.css'
style='\n.result-tabs .segmented{flex-wrap:wrap}.metric-explainer p{line-height:1.9}.refusal-case{margin-top:15px}#human-review-panel{scroll-margin-top:24px}\n'
text=p.read_text(encoding='utf8')
if style not in text:p.write_text(text+style,encoding='utf8')
print('Result navigation updated')
