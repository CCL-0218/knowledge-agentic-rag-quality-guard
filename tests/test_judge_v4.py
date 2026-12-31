import copy

from app import judge_v4, gate
from test_judge_v3 import sample


def test_heading_exact_source_nominal_and_blank_line_are_required():
    args = list(sample())
    args[3] = '申请流程\n\n须在两个工作日内归还。'
    args[4] = [{'text': '申请流程\n\n设备须在两个工作日内归还。'}]
    result = judge_v4.calculate(*args)
    assert result['status'] == 'scored' and result['faithfulness']['score'] == 1
    assert result['format_exclusions'][0]['quote'] == '申请流程'
    assert result['rubric_version'] == judge_v4.VERSION
    changed = copy.deepcopy(args)
    changed[4][0]['text'] = '设备须在两个工作日内归还。'
    assert judge_v4.calculate(*changed)['status'] == 'unknown'


def test_heading_cannot_hide_unexamined_factual_commitment():
    args = list(sample())
    args[3] = '申请流程\n\n须在两个工作日内归还。手续费为八十元。'
    args[4] = [{'text': '申请流程\n\n设备须在两个工作日内归还。'}]
    assert judge_v4.calculate(*args)['status'] == 'unknown'
    args[3] = '手续费为八十元\n\n须在两个工作日内归还。'
    args[4] = [{'text': '手续费为八十元\n\n设备须在两个工作日内归还。'}]
    assert judge_v4.calculate(*args)['status'] == 'unknown'


def test_v4_protocol_uses_production_parser(client, admin):
    assert client.put('/api/judge/config', headers=admin, json={'model': 'test', 'prompt_version': judge_v4.VERSION}).status_code == 200
    assert client.post('/api/judge/test', headers=admin, json={'mode': 'protocol'}).json()['ok']


def test_v4_machine_score_cannot_auto_pass():
    from test_studio_policy import snapshot, summary
    s = snapshot(); s['judge'] = {'prompt_version': judge_v4.VERSION}
    assert gate.evaluate(s, summary(), 'completed')['status'] == 'inconclusive'
