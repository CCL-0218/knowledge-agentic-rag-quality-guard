import copy
import json

import pytest

from app.judge_rubric import calculate
from app import judge
import asyncio
import httpx

ANSWER = "提前3个工作日申请。经理必须当天批准。"
CONTEXTS = [{"text": "年假应提前3个工作日申请。"}]


def assessment():
    return {"claims": [
        {"claim": "提前3个工作日申请。", "verdict": "supported", "evidence": [
            {"context_index": 0, "quote": "提前3个工作日申请"}], "reason": "期限受到原文支持。"},
        {"claim": "经理必须当天批准。", "verdict": "unsupported", "evidence": [], "reason": "原文没有规定批准期限。"}],
        "requirements": [{"requirement": "申请期限", "coverage": "full", "answer_quote": "提前3个工作日申请。", "reason": "直接回答期限。"},
                         {"requirement": "审批人", "coverage": "missing", "answer_quote": "", "reason": "本测试标注为未覆盖。"}],
        "focus": "focused", "focus_reason": "内容围绕申请流程。"}


def test_scores_computed_from_claims_and_requirements_not_model_totals():
    result = calculate(json.dumps(assessment()), ANSWER, CONTEXTS)
    assert result['faithfulness']['score'] == .5
    assert result['relevancy']['score'] == .5
    assert result['review_required']
    assert result['calibration_status'] == 'not_human_calibrated'


@pytest.mark.parametrize('mutation', ['invented_quote', 'bad_index', 'invented_claim', 'missing_evidence',
                                      'duplicate_claim', 'overlap', 'bad_answer_quote', 'model_score', 'bad_focus'])
def test_rejects_unverifiable_or_inconsistent_assessment(mutation):
    item = assessment()
    if mutation == 'invented_quote': item['claims'][0]['evidence'][0]['quote'] = '原文不存在的证据'
    elif mutation == 'bad_index': item['claims'][0]['evidence'][0]['context_index'] = 99
    elif mutation == 'invented_claim': item['claims'][0]['claim'] = '回答中没有的陈述'
    elif mutation == 'missing_evidence': item['claims'][0]['evidence'] = []
    elif mutation == 'duplicate_claim': item['claims'].append(copy.deepcopy(item['claims'][0]))
    elif mutation == 'overlap': item['claims'][1]['claim'] = '3个工作日申请。'
    elif mutation == 'bad_answer_quote': item['requirements'][0]['answer_quote'] = '回答中不存在'
    elif mutation == 'model_score': item['score'] = 1
    elif mutation == 'bad_focus': item['focus'] = 'off_topic'
    with pytest.raises(ValueError): calculate(json.dumps(item), ANSWER, CONTEXTS)


@pytest.mark.parametrize('empty', [False, True])
def test_ambiguity_or_empty_claims_are_unknown_not_perfect(empty):
    item = assessment()
    if empty: item['claims'] = []
    else: item['claims'][0]['verdict'] = 'ambiguous'
    result = calculate(json.dumps(item), ANSWER, CONTEXTS)
    assert result['status'] == 'unknown' and result['faithfulness'] is None


def test_contradiction_zero_and_digression_penalty():
    item = assessment()
    item['claims'] = [item['claims'][0]]
    item['claims'][0]['verdict'] = 'contradicted'
    item['focus'] = 'major_digression'
    result = calculate(json.dumps(item), '提前3个工作日申请。', CONTEXTS)
    assert result['faithfulness']['score'] == 0
    assert result['relevancy']['score'] == .25


def test_omitted_substantive_answer_is_unknown():
    item = assessment()
    item['claims'] = item['claims'][:1]
    result = calculate(json.dumps(item), ANSWER, CONTEXTS)
    assert result['status'] == 'unknown'
    assert any('未被事实拆分覆盖' in x for x in result['review_reasons'])


def test_v2_protocol_diagnostic_uses_actual_parser(client, admin):
    response = client.put('/api/judge/config', headers=admin, json={
        'model': 'protocol-test-only', 'prompt_version': 'quality-judge-evidence-v2'})
    assert response.status_code == 200
    response = client.post('/api/judge/test', headers=admin, json={'mode': 'protocol'})
    assert response.status_code == 200 and response.json()['ok']


def test_v2_actual_request_json_mode_and_frozen_scoring_contract():
    cfg = judge.snapshot({'enabled': True, 'model': 'test-only', 'base_url': 'http://test/v1',
        'prompt_version': 'quality-judge-evidence-v2', 'max_tokens': 4000, 'timeout_seconds': 5})
    assert cfg['scoring_contract']['coverage']['partial'] == .5
    def responder(request):
        body = json.loads(request.content)
        assert body['response_format'] == {'type': 'json_object'}
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {
            'content': json.dumps(assessment())}}]})
    result = asyncio.run(judge.score(cfg, {'question': '测试问题', 'ground_truth': '参考答案'},
        {'status': 'answered', 'answer': ANSWER, 'attempts': [{'contexts': CONTEXTS}]},
        transport=httpx.MockTransport(responder)))
    assert result['status'] == 'scored' and result['faithfulness']['score'] == .5
