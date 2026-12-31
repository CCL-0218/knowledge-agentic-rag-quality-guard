"""Separate diagnostic runs. References never enter judge requests or business gates."""
import asyncio,copy,hashlib,io,json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException,Response
from pydantic import BaseModel,ConfigDict,Field
from sqlalchemy import select
from .db import CalibrationRun,Session,now
from .security import roles,audit
from . import judge

router=APIRouter(prefix='/api',tags=['评分可信度诊断'])
READ=roles('admin','engineer','business')
EXECUTE=roles('admin','engineer')
ROOT=Path(__file__).resolve().parents[1]
executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='calibration')

def suite():
    path=ROOT/'fixtures/calibration/delivery-diagnostic-v1.json'
    data=json.loads(path.read_text(encoding='utf8'))
    return data,hashlib.sha256(path.read_bytes()).hexdigest()

def statistics(items):
    # Every attempted case remains visible, including unknowns and faults.
    pairs={}
    for metric in ('faithfulness','relevancy'):
        expected=[r for r in items if r['reference'].get(metric) is not None]
        deltas=[abs(r['observed'][metric]-r['reference'][metric]) for r in expected if r['observed'].get(metric) is not None]
        pairs[metric]={'expected_count':len(expected),'paired_count':len(deltas),'missing_count':len(expected)-len(deltas),
            'mae':sum(deltas)/len(deltas) if deltas else None,'within_0_1':sum(x<=.100000001 for x in deltas)/len(deltas) if deltas else None}
    unexpected_unknown=sum(r['observed']['status']=='unknown' and r['reference']['expected_status']!='unknown' for r in items)
    return {'total':len(items),'matched_count':sum(r['matched'] for r in items),'agreement_rate':sum(r['matched'] for r in items)/len(items) if items else None,
        'unexpected_unknown':unexpected_unknown,'expected_conflicts':sum(r['reference']['expected_status']=='unknown' for r in items),
        'metrics':pairs,'mismatch_ids':[r['id'] for r in items if not r['matched']],
        'reference_kind':'ai','notice':'与AI编写合成参考的一致性，不是人类金标准确率。未知及连接故障不删除，缺失分数不计0。'}

def observed(case,result):
    ref=case['reference']
    if case['category']=='refusal':
        values={'status':'refusal','faithfulness':None,'relevancy':None,'refusal_correct':case['response_status']=='refused'}
    else:
        values={'status':result['status'],'faithfulness':(result.get('faithfulness') or {}).get('score'),
            'relevancy':(result.get('relevancy') or {}).get('score'),'refusal_correct':None}
    matched=values['status']==ref['expected_status']
    if ref['expected_status']=='unknown':
        # A transport failure is never evidence that the judge detected conflict.
        matched=matched and result.get('error')=='judge_context_conflict' and bool(result.get('conflict_check',{}).get('conflicts'))
    for metric in ('faithfulness','relevancy'):
        if ref.get(metric) is not None:
            matched=matched and values[metric] is not None and abs(values[metric]-ref[metric])<=.100000001
    if case['category']=='refusal':matched=matched and values['refusal_correct']==ref['refusal_correct']
    return {'id':case['id'],'category':case['category'],'question':case['question'],'answer':case['answer'],'contexts':case['contexts'],
        'reference':ref,'observed':values,'matched':bool(matched),'judge':result,
        'review_note':'待核对范围、证据与评分理由；若为调用故障应先排查连接，不改写参考凑分。' if not matched else '符合该条合成参考；仍非人类验收。'}

async def execute_async(run_id):
    with Session.begin() as db:
        run=db.get(CalibrationRun,run_id)
        run.status='running'
        snapshot=copy.deepcopy(run.snapshot)
        mode=run.mode
    cases=snapshot['suite']['cases']
    recording=None
    if mode=='recorded':
        recording=json.loads((ROOT/'fixtures/calibration/recorded-delivery-v1.json').read_text(encoding='utf8'))
        if recording['suite_digest']!=snapshot['suite_digest']:
            raise ValueError('Recording suite digest mismatch')
    results=[]
    for case in cases:
        if mode=='recorded':
            grade=copy.deepcopy(recording['grades'][case['id']])
        elif case['category']=='refusal':
            grade={'status':'not_applicable_refusal','faithfulness':None,'relevancy':None}
        else:
            # Explicit whitelist excludes reference labels, category and expected answer.
            request={'question':case['question'],'ground_truth':'','previous_question':'','history':[]}
            response={'status':case['response_status'],'answer':case['answer'],
                'attempts':[{'contexts':[{'doc_id':'original-diagnostic','chunk_id':str(i),'text':t} for i,t in enumerate(case['contexts'])]}]}
            grade=await judge.score(snapshot['judge'],request,response)
        results.append(observed(case,grade))
        with Session.begin() as db:
            run=db.get(CalibrationRun,run_id)
            run.payload={'items':results,'summary':statistics(results),'progress':len(results)}
    with Session.begin() as db:
        run=db.get(CalibrationRun,run_id)
        run.status='completed_with_mismatches' if any(not r['matched'] for r in results) else 'completed'
        run.completed_at=now()

def execute(run_id):
    try:asyncio.run(execute_async(run_id))
    except Exception:
        with Session.begin() as db:
            run=db.get(CalibrationRun,run_id)
            if run:
                run.status='failed';run.completed_at=now()
                run.payload={**run.payload,'error':'诊断执行失败，已保留已完成样例；请检查语料版本、服务与本机日志。'}

def present(run,detail=False):
    snap=run.snapshot or {}
    value={'id':run.id,'name':run.name,'suite_id':run.suite_id,'suite_digest':run.suite_digest,'mode':run.mode,'status':run.status,
        'created_by':run.created_by,'created_at':run.created_at.isoformat(),'completed_at':run.completed_at.isoformat() if run.completed_at else None,
        'progress':run.payload.get('progress',0),'total':len(snap.get('suite',{}).get('cases',[])),
        'summary':run.payload.get('summary',{}),'reference_kind':'ai','not_human_gold':True,
        'judge':{k:snap.get('judge',{}).get(k) for k in ('model','prompt_version','prompt_sha256')},
        'source_notice':'历史真实裁判输出的离线回放；不是本次实时连通验证。' if run.mode=='recorded' else '真实裁判调用；失败和未知保留。'}
    if detail:value.update(items=run.payload.get('items',[]),error=run.payload.get('error'))
    return value

class RunIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(default='六类24例评分可信度诊断',min_length=1,max_length=120)
    mode:Literal['live','recorded']='live'

@router.get('/calibration/suite')
def get_suite(user=Depends(READ)):
    data,digest=suite()
    return {**data,'digest':digest,'recording_available':(ROOT/'fixtures/calibration/recorded-delivery-v1.json').exists()}

@router.post('/calibrations',status_code=202)
def create_run(body:RunIn,user=Depends(EXECUTE)):
    data,digest=suite()
    config=judge.config()
    if body.mode=='live' and not config.get('enabled'):raise HTTPException(422,'请先启用并测试真实裁判配置。')
    if body.mode=='recorded':
        path=ROOT/'fixtures/calibration/recorded-delivery-v1.json'
        if not path.exists():raise HTTPException(422,'没有匹配的真实历史裁判记录，不能伪造离线分数。')
        recording=json.loads(path.read_text(encoding='utf8'))
        if recording['suite_digest']!=digest:raise HTTPException(409,'历史记录与诊断集不匹配。')
        js=recording['judge_identity']
    else:js=judge.snapshot(config)
    with Session.begin() as db:
        run=CalibrationRun(name=body.name,suite_id=data['id'],suite_digest=digest,mode=body.mode,created_by=user.username,
            snapshot={'suite':data,'suite_digest':digest,'judge':js},payload={})
        db.add(run);db.flush();rid=run.id
    audit(user.username,'calibration.create',f'{rid}:{body.mode}:{digest}')
    executor.submit(execute,rid)
    return {'id':rid,'status':'queued'}

@router.get('/calibrations')
def list_runs(user=Depends(READ)):
    with Session() as db:return [present(r) for r in db.scalars(select(CalibrationRun).order_by(CalibrationRun.id.desc()))]

@router.get('/calibrations/{run_id}')
def get_run(run_id:int,user=Depends(READ)):
    with Session() as db:
        run=db.get(CalibrationRun,run_id)
        if not run:raise HTTPException(404,'诊断任务不存在')
        return present(run,True)

@router.get('/calibrations/{run_id}/report')
def export_run(run_id:int,format:Literal['json','docx']='json',user=Depends(READ)):
    data=get_run(run_id,user)
    if format=='json':
        return Response(json.dumps(data,ensure_ascii=False,indent=2),media_type='application/json',headers={'Content-Disposition':f'attachment; filename="calibration-{run_id}.json"'})
    from docx import Document
    from docx.shared import Pt
    from docx.oxml.ns import qn
    doc=Document();doc.add_heading('质量卫士 · 评分可信度诊断',0)
    for name in ('Normal','Title','Heading 1','Heading 2'):
        style=doc.styles[name];style.font.name='Times New Roman'
        style.element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),'SimSun')
    doc.styles['Normal'].font.size=Pt(11)
    doc.add_paragraph('参考标签由AI编写，非人类金标；本报告不能证明生产准确率。')
    doc.add_paragraph(f"任务 #{run_id}；模式：{data['mode']}；{data['source_notice']}")
    doc.add_paragraph(f"模型：{data['judge'].get('model')}；提示词：{data['judge'].get('prompt_version')}；语料摘要：{data['suite_digest']}。")
    summary=data['summary']
    doc.add_heading('范围与完整性',1)
    doc.add_paragraph(f"完成{summary.get('total',0)}例，与AI参考一致{summary.get('matched_count',0)}例，非预期未知{summary.get('unexpected_unknown',0)}例。四条证据冲突本来就应保留未知，不能用连接失败冒充冲突识别成功。四条拒答样例采用响应标志核对，其余二十条调用真实裁判或回放对应历史真实输出。")
    table=doc.add_table(rows=1,cols=5);table.style='Table Grid'
    for cell,title in zip(table.rows[0].cells,('指标','可比较','应比较','缺失','平均绝对误差MAE')):cell.text=title
    for metric,label in [('faithfulness','忠实度'),('relevancy','相关性')]:
        value=summary.get('metrics',{}).get(metric,{})
        for cell,text in zip(table.add_row().cells,(label,value.get('paired_count',0),value.get('expected_count',0),value.get('missing_count',0),value.get('mae'))):cell.text='未取得' if text is None else str(text)
    doc.add_heading('分歧与解释',1)
    mismatches=[i for i in data['items'] if not i['matched']]
    doc.add_paragraph('本轮未发现超出预设容差的参考分歧；不代表真实业务无误判。' if not mismatches else '分歧编号：'+'、'.join(i['id'] for i in mismatches))
    doc.add_paragraph('历史HR任务中的AI再审分歧另附具名来源、时间和证据说明；AI判断不自动覆盖机器原分，也不计人类批准。')
    doc.add_heading('逐例证据与对照',1)
    for item in data['items']:
        doc.add_heading(item['id']+' · '+item['category'],2)
        for title,key in [('问题','question'),('回答','answer'),('参考','reference'),('机器','observed')]:doc.add_paragraph(f'{title}：{item[key]}')
        for context in item['contexts']:doc.add_paragraph('原文：'+context)
        doc.add_paragraph('一致：'+str(item['matched'])+'；'+item['review_note'])
    out=io.BytesIO();doc.save(out)
    return Response(out.getvalue(),media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',headers={'Content-Disposition':f'attachment; filename="calibration-{run_id}.docx"'})
