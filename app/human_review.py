"""Append-only human decisions bound to immutable result content, not score edits."""
import hashlib
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from .db import Audit, Evaluation, Result, Session
from .security import roles
from .gate import required_metrics, evaluate

router = APIRouter(prefix='/api', tags=['人工评分复核'])
READ = roles('admin', 'engineer', 'business')
REVIEW = roles('admin', 'business')


def digest(task, result):
    content = {'snapshot': task.snapshot, 'result': result.payload}
    return hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    fingerprint: str = Field(pattern=r'^[a-f0-9]{64}$')
    decision: Literal['approve', 'reject']
    faithfulness: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False, strict=True)
    relevancy: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False, strict=True)
    reason: str = Field(min_length=10, max_length=1000)
    reviewer_kind: Literal['human', 'ai'] = 'human'
    review_method: str = Field(default='standard', max_length=200)


def state(db, task):
    rows = db.scalars(select(Result).where(Result.evaluation_id == task.id).order_by(Result.id)).all()
    events = db.scalars(select(Audit).where(Audit.action.in_(['result.human_review', 'result.ai_review']),
        Audit.detail.contains(f'"task_id": {task.id}')).order_by(Audit.id)).all()
    latest, assisted = {}, {}
    for event in events:
        item = json.loads(event.detail)
        if item.get('task_id') != task.id:
            continue
        kind = 'ai' if event.action == 'result.ai_review' else 'human'
        target = assisted if kind == 'ai' else latest
        target[item['result_id']] = {**item, 'reviewer_kind': kind, 'reviewer': event.actor,
            'reviewer_display': 'AI审核（Codex）' if kind == 'ai' else event.actor,
            'reviewed_at': event.created_at.isoformat()}
    items = []
    for row in rows:
        fingerprint = digest(task, row)
        review = latest.get(row.id)
        if review and review['fingerprint'] != fingerprint:
            review = None
        ai_review = assisted.get(row.id)
        if ai_review and ai_review['fingerprint'] != fingerprint:
            ai_review = None
        applicable = not ((row.payload.get('case') or {}).get('expected_refusal') or
                          (row.payload.get('response') or {}).get('status') == 'refused')
        items.append({'result_id': row.id, 'fingerprint': fingerprint, 'review': review,
            'ai_review': ai_review, 'score_applicable': applicable})
    blockers = []
    if task.status != 'completed':
        blockers.append('任务须完整完成且没有执行或裁判未知错误；修复并新建全量任务后再放行')
    if (task.summary or {}).get('fault_count') or (task.summary or {}).get('judge_unknown_count'):
        blockers.append('摘要存在故障或未知评分，不能人工覆盖后直接放行')
    if task.snapshot.get('retry'):
        blockers.append('重试子集不能替代全量验收')
    if task.snapshot.get('recorded_demo'):
        blockers.append('交付包中的历史演示记录不能作为新环境真实服务的发布依据')
    frozen_ids = [c.get('id') for c in task.snapshot.get('cases', [])]
    if not items or sorted(r.case_id for r in rows) != sorted(frozen_ids):
        blockers.append('完整结果数量与冻结题集不一致或为空')
    if any(not i['review'] for i in items):
        blockers.append('存在未复核的结果')
    if any(i['review'] and i['review']['decision'] != 'approve' for i in items):
        blockers.append('存在人工拒绝结果')
    cfg = task.snapshot.get('gate') or {}
    required = required_metrics(cfg)
    if not cfg.get('enabled') or any(m not in cfg.get('thresholds', {}) for m in required):
        blockers.append('任务未冻结完整的门禁阈值')
    scores = {m: (task.summary or {}).get(m) for m in ('recall', 'precision')}
    scored_items = [i for i in items if i['score_applicable']]
    for metric in ('faithfulness', 'relevancy'):
        scores[metric] = sum(i['review'][metric] for i in scored_items) / len(scored_items) if scored_items and all(i['review'] and i['review'][metric] is not None for i in scored_items) else None
    for metric, value in scores.items():
        if metric not in required:
            continue
        if value is None or value < cfg.get('thresholds', {}).get(metric, 1):
            blockers.append(f'{metric} 缺失或未达到冻结阈值')
    minimum = cfg.get('minimum_scored_samples', 1)
    if len(scored_items) < minimum or (task.summary or {}).get('scored_count', 0) < minimum:
        blockers.append('有效复核或检索样本不足')
    if (task.snapshot.get('connection') or {}).get('mode') == 'fixture':
        blockers.append('样例适配器任务不能作为真实服务发布依据')
    if cfg.get('policy') == 'unified_v2':
        checked_summary = {**(task.summary or {}), **scores, 'judge_scored_count': len(scored_items),
            'zero_faithfulness_count': sum(bool(i['review']) and i['review']['faithfulness'] == 0 for i in scored_items)}
        checked_snapshot = {**task.snapshot, 'judge': {'prompt_version': 'human-reviewed'}}
        checked = evaluate(checked_snapshot, checked_summary, task.status)
        if checked['status'] != 'pass':
            blockers.extend(checked['reasons'])
        if any(i['review'] and i['score_applicable'] and i['review']['faithfulness'] == 0 for i in items):
            blockers.append('人工复核存在忠实度为零的回答')
    return {'task_id': task.id, 'status': 'blocked' if blockers else 'human_approved',
            'scope': '此冻结任务的人工质量验收；不代表基础设施或三组生产联调验收',
            'blockers': blockers, 'scores': scores, 'items': items,
            'progress': {'total': len(items), 'human_reviewed': sum(bool(i['review']) for i in items),
                'human_pending': sum(not i['review'] for i in items),
                'human_rejected': sum(bool(i['review']) and i['review']['decision']=='reject' for i in items),
                'ai_reviewed': sum(bool(i['ai_review']) for i in items)},
            'ai_review_notice': 'AI审核单独记录，不计入人工批准或人类校准样本。'}


@router.get('/tasks/{task_id}/human-review')
def task_review(task_id: int, user=Depends(READ)):
    with Session() as db:
        task = db.get(Evaluation, task_id)
        if not task:
            raise HTTPException(404, '任务不存在')
        return state(db, task)


@router.post('/results/{result_id}/human-review')
def review_result(result_id: int, body: ReviewIn, user=Depends(REVIEW)):
    if not body.reason.strip() or len(body.reason.strip()) < 10:
        raise HTTPException(422, '请填写至少十字的具体证据核验说明')
    with Session.begin() as db:
        result = db.get(Result, result_id)
        if not result:
            raise HTTPException(404, '结果不存在')
        task = db.get(Evaluation, result.evaluation_id)
        if task.status not in ('completed', 'completed_with_errors'):
            raise HTTPException(409, '只能复核已完成的任务')
        if body.fingerprint != digest(task, result):
            raise HTTPException(409, '结果已变化，请重新读取并核验')
        applicable = not ((result.payload.get('case') or {}).get('expected_refusal') or
                          (result.payload.get('response') or {}).get('status') == 'refused')
        if applicable != (body.faithfulness is not None and body.relevancy is not None) or ((body.faithfulness is None) != (body.relevancy is None)):
            raise HTTPException(422, '普通回答须提供两项人工分数；拒答题须保留两项空分，单独复核结论')
        # Write and decision share one transaction; never edit original payload/gate.
        db.add(Audit(actor=user.username, action='result.ai_review' if body.reviewer_kind=='ai' else 'result.human_review', detail=json.dumps({
            **body.model_dump(), 'result_id': result.id, 'task_id': task.id}, ensure_ascii=False)))
        db.flush()
        return state(db, task)


def result_context(db, result_id):
    result = db.get(Result, result_id)
    if not result:
        raise HTTPException(404, '结果不存在')
    task = db.get(Evaluation, result.evaluation_id)
    return result, task


@router.get('/results/{result_id}/blind-review')
def blind_item(result_id: int, user=Depends(READ)):
    with Session() as db:
        row, task = result_context(db, result_id)
        data=row.payload
        case, response=data.get('case',{}),data.get('response',{})
        attempts=response.get('attempts',[])
        return {'task_id':task.id,'result_id':row.id,'fingerprint':digest(task,row),
            'external_id':case.get('external_id',''),'scenario':case.get('scenario','positive'),
            'question':case.get('question',''),'previous_question':case.get('previous_question',''),
            'history':case.get('history',[]),'answer':response.get('answer',''),
            'response_status':response.get('status',''),'expected_refusal':bool(case.get('expected_refusal')),
            'contexts':attempts[-1].get('contexts',[]) if attempts else [],
            'score_applicable':not(case.get('expected_refusal') or response.get('status')=='refused'),
            'interface_notice':'此入口先隐藏机器分数与标准答案；不证明审阅者从未查看其他页面或历史报告。',
            'rubric':{'faithfulness':'回答事实是否有原文支持；不得用标准答案替代上下文。',
                'relevancy':'是否覆盖全部显式问题，遗漏与实际无关内容分开核对。',
                'refusal':'无依据应拒答；有依据却拒答也应记录问题。'}}


@router.get('/results/{result_id}/review-comparison')
def comparison(result_id: int, reviewer_kind: Literal['human','ai']='human', user=Depends(READ)):
    with Session() as db:
        row,task=result_context(db,result_id)
        item=next(i for i in state(db,task)['items'] if i['result_id']==row.id)
        reference=item['ai_review' if reviewer_kind=='ai' else 'review']
        if not reference or reference['reviewer']!=user.username:
            raise HTTPException(409,'请当前账号先保存本条独立评分，再查看机器对照。')
        metrics=row.payload.get('metrics',{})
        return {'result_id':row.id,'review':reference,'machine':{m:metrics.get(m) for m in ('faithfulness','relevancy')},
            'judge_status':(row.payload.get('judge') or {}).get('status'),
            'differences':{m: round(abs(metrics[m]-reference[m]),6) if metrics.get(m) is not None and reference.get(m) is not None else None for m in ('faithfulness','relevancy')},
            'judge':row.payload.get('judge'), 'ground_truth':row.payload.get('case',{}).get('ground_truth','')}


@router.get('/tasks/{task_id}/review-agreement')
def review_agreement(task_id:int, user=Depends(READ)):
    with Session() as db:
        task=db.get(Evaluation,task_id)
        if not task: raise HTTPException(404,'任务不存在')
        current=state(db,task)
        rows={r.id:r.payload for r in db.scalars(select(Result).where(Result.evaluation_id==task_id))}
        groups={}
        for kind,key in [('human','review'),('ai','ai_review')]:
            values=[]
            for item in current['items']:
                ref=item[key]
                if not ref: continue
                machine=rows[item['result_id']].get('metrics',{})
                values.append({'result_id':item['result_id'],'external_id':rows[item['result_id']].get('case',{}).get('external_id',''),
                    'reference':ref, 'machine':{m:machine.get(m) for m in ('faithfulness','relevancy')},
                    'differences':{m:abs(machine[m]-ref[m]) if machine.get(m) is not None and ref.get(m) is not None else None for m in ('faithfulness','relevancy')}})
            means={}
            for metric in ('faithfulness','relevancy'):
                deltas=[v['differences'][metric] for v in values if v['differences'][metric] is not None]
                means[metric]={'count':len(deltas),'mae':sum(deltas)/len(deltas) if deltas else None,
                    'within_0_1':sum(d<=.100000001 for d in deltas)/len(deltas) if deltas else None}
            groups[kind]={'reference_kind':kind,'reviewed_count':len(values),'metrics':means,'items':values,
                'notice':'人类具名复核对照' if kind=='human' else 'AI再审与机器裁判对照，不是人类金标准确率。'}
        return {'task_id':task_id,'groups':groups,'progress':current['progress']}
