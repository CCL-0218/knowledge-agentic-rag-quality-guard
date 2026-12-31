import asyncio
import copy
import json

import httpx
import pytest

from app import judge, judge_v3
from app.gate import evaluate


def sample(answer='须在两个工作日内归还。'):
    facts = {'claims': [{'claim': '须在两个工作日内归还。', 'verdict': 'supported',
        'evidence': [{'context_index': 0, 'quote': '须在两个工作日内归还'}], 'reason': '期限与原文一致。'}]}
    topical = {'requirements': [{'requirement': '归还期限', 'coverage': 'full', 'answer_quote': answer,
        'reason': '完整回答归还期限。'}], 'focus': 'focused', 'focus_reason': '仅讨论归还期限。'}
    conflicts = {'checked_indices': [0], 'conflicts': [], 'reason': '未发现互斥事实。'}
    contexts = [{'text': '设备须在两个工作日内归还。'}]
    return facts, topical, conflicts, answer, contexts


@pytest.mark.parametrize('answer', ['须在两个工作日内归还。', '须在两个工作日内归还。须在两个工作日内归还。', '您好，须在两个工作日内归还。谢谢。'])
def test_polite_and_exact_repeated_facts_are_scored(answer):
    result = judge_v3.calculate(*sample(answer))
    assert result['status'] == 'scored'
    assert result['faithfulness']['score'] == result['relevancy']['score'] == 1
    assert result['review_required']
    assert result['calculation']['total_claims'] == 1


def test_unexamined_fact_not_hidden_by_politeness():
    result = judge_v3.calculate(*sample('您好，须在两个工作日内归还。谢谢。额外费用是五百元。'))
    assert result['status'] == 'unknown'


def test_conflict_overrides_scores_and_validates_both_quotes():
    args = list(sample())
    args[-1].append({'text': '同一设备不得在两个工作日内归还。'})
    args[2]['checked_indices'] = [0, 1]
    args[2]['conflicts'] = [{'left': {'context_index': 0, 'quote': '设备须在两个工作日内归还'},
        'right': {'context_index': 1, 'quote': '同一设备不得在两个工作日内归还'}, 'reason': '同一要求互相矛盾。'}]
    result = judge_v3.calculate(*args)
    assert result['status'] == 'unknown' and result['faithfulness'] is None
    args[2]['conflicts'][0]['right']['quote'] = '伪造证据'
    with pytest.raises(ValueError):
        judge_v3.calculate(*args)


def test_all_contexts_checked_and_consistent_duplicate_required():
    args = list(sample())
    args[2]['checked_indices'] = []
    with pytest.raises(ValueError):
        judge_v3.calculate(*args)
    args = list(sample())
    c = copy.deepcopy(args[0]['claims'][0]); c['verdict'] = 'unsupported'
    args[0]['claims'].append(c)
    with pytest.raises(ValueError):
        judge_v3.calculate(*args)


def test_relevance_request_does_not_include_evidence_or_ground_truth():
    facts, topical, conflict, answer, contexts = sample()
    seen = []
    def respond(request):
        body = json.loads(request.content)
        prompt = body['messages'][0]['content']; data = json.loads(body['messages'][1]['content'])
        seen.append(prompt)
        if prompt == judge_v3.RELEVANCE:
            assert 'contexts' not in data and 'ground_truth' not in data
            output = topical
        elif prompt == judge_v3.EVIDENCE: output = facts
        else: output = conflict
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(output)}}]})
    cfg = judge.snapshot({'enabled': True, 'model': 'mock', 'base_url': 'http://mock/v1', 'max_tokens': 4000,
                          'timeout_seconds': 5, 'prompt_version': judge_v3.VERSION})
    result = asyncio.run(judge.score(cfg, {'question': '归还期限？', 'ground_truth': 'hidden'},
        {'status': 'answered', 'answer': answer, 'attempts': [{'contexts': contexts}]}, transport=httpx.MockTransport(respond)))
    assert len(seen) == 3 and result['status'] == 'scored'
    assert set(result['stages']) == {'evidence', 'relevance', 'conflict'}


def test_v3_protocol_diagnostic(client, admin):
    assert client.put('/api/judge/config', headers=admin, json={'model': 'test', 'prompt_version': judge_v3.VERSION}).status_code == 200
    assert client.post('/api/judge/test', headers=admin, json={'mode': 'protocol'}).json()['ok']


def test_uncalibrated_v3_cannot_auto_pass():
    metrics = {m: 1 for m in ('recall', 'precision', 'faithfulness', 'relevancy')}
    snapshot = {'gate': {'enabled': True, 'thresholds': metrics, 'minimum_scored_samples': 1},
                'judge': {'prompt_version': judge_v3.VERSION}}
    summary = {**metrics, 'scored_count': 10, 'judge_scored_count': 10}
    assert evaluate(snapshot, summary, 'completed')['status'] == 'inconclusive'
    summary['faithfulness'] = 0
    assert evaluate(snapshot, summary, 'completed')['status'] == 'fail'
