"""Export concrete evidence for an independent person; never submit approvals."""
import csv,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx
from sqlalchemy import select
from app.db import Session,Evaluation,User,Result
from app.security import token_for

task_id=int(sys.argv[1]) if len(sys.argv)>1 else 8
root=Path(__file__).resolve().parents[1]
out=root/'data/exports/HR原文验收题集-v2'
with Session() as db:
    task=db.get(Evaluation,task_id)
    assert task.status in ('completed','completed_with_errors'), 'Task is not complete'
    results=[r.payload for r in db.scalars(select(Result).where(Result.evaluation_id==task_id).order_by(Result.case_id))]
    token=token_for(db.scalar(select(User).where(User.role=='admin')))
with httpx.Client(base_url='http://127.0.0.1:8020',headers={'Authorization':'Bearer '+token},trust_env=False,timeout=90) as client:
    for fmt in ('json','docx'):
        r=client.get(f'/api/evaluations/{task_id}/report',params={'format':fmt}).raise_for_status()
        (out/f'任务{task_id}-完整评测报告.{fmt}').write_bytes(r.content)
    review=client.get(f'/api/tasks/{task_id}/human-review').raise_for_status().json()
    (out/f'任务{task_id}-人工复核状态.json').write_text(json.dumps(review,ensure_ascii=False,indent=2),encoding='utf8')
header=[f'# 任务{task_id} · 独立人工复核材料','',
    '本文件由程序汇总，不是人工批准。请业务复核人逐条核对问题、回答、完整来源和计算，回到网页具名提交评分与通过/拒绝。不得将本次审批档位解释确认误认为对全部结果的人工放行。',
    f'任务状态：{task.status}；门禁：{task.gate["status"]}；机器状态：{task.gate.get("machine_status","未达标或不可判定")}。',
    f'题集冻结版本：{task.snapshot["frozen_version"]["id"]}。裁判提示词SHA256：{task.snapshot["judge"]["prompt_sha256"]}。',
    '忠实度评回答是否被实际上下文支持，相关性评是否完整回应问题；拒答题不填这两项分数，单独核对是否应拒答。',
    '']
for r in results:
    case,response,metrics=r['case'],r['response'],r['metrics']
    header += [f'## {case["external_id"]} · {case["scenario"]}',f'问题：{case["question"]}',
        f'前问：{case.get("previous_question","")}',f'参考答案（AI编写，待复核）：{case["ground_truth"]}',
        f'实际回答（{response["status"]}）：\n\n{response.get("answer","")}',
        f'机器评分：忠实度={metrics.get("faithfulness")}；相关性={metrics.get("relevancy")}；检索Recall={metrics.get("recall")}。',
        '### 实际生成上下文']
    attempts=response.get('attempts',[])
    for context in attempts[-1].get('contexts',[]) if attempts else []:
        header += [f"来源 {context['doc_id']} / {context['chunk_id']}：\n\n{context['text']}"]
    header += ['人工结论：□通过 □拒绝；人工忠实度：____；人工相关性：____；具名复核人及证据说明：____','']
(out/f'任务{task_id}-逐题人工复核材料.md').write_text('\n\n'.join(header),encoding='utf8')
with (out/f'任务{task_id}-人工复核空表.csv').open('w',encoding='utf-8-sig',newline='') as stream:
    writer=csv.writer(stream)
    writer.writerow(['编号','问题','参考答案','实际状态','实际回答','机器忠实度','机器相关性','人工结论（待填）','人工忠实度（待填）','人工相关性（待填）','复核人（待填）','证据说明（待填）'])
    for r in results:
        writer.writerow([r['case']['external_id'],r['case']['question'],r['case']['ground_truth'],r['response']['status'],r['response'].get('answer',''),r['metrics'].get('faithfulness'),r['metrics'].get('relevancy'),'','','','',''])
receipt={'task_id':task.id,'summary':task.summary,'gate':task.gate,'prompt_sha256':task.snapshot['judge']['prompt_sha256'],'independent_human_review_submitted_by_agent':False}
(out/f'任务{task_id}-结果摘要.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({'task_id':task.id,'status':task.status,'progress':task.progress,'summary':task.summary,'gate':task.gate},ensure_ascii=True))
