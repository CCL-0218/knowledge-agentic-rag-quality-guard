import pytest
from app import judge_v5, gate


def inputs(answer, context):
    _, units, _ = judge_v5.segment(answer, [{'text':context}])
    facts={'units':[{'unit_index':i,'verdict':'supported','evidence':[{'context_index':0,'quote':context}], 'reason':'原文明示该条款。'} for i,_ in enumerate(units)]}
    topical={'requirements':[{'requirement':'期限','coverage':'full','answer_quote':units[0],'reason':'直接回答所问期限。'}], 'focus':'focused','focus_reason':'没有无关话题。'}
    conflict={'checked_indices':[0],'candidates':[],'reason':'原文未发现互斥规定。'}
    return facts, topical, conflict


def test_exhaustive_units_and_original_heading():
    a='法定年休假\n\n累计工作满一年有五天。其他单位年限也计入。 [1]'
    args=inputs(a,a[:-4])
    result=judge_v5.calculate(*args,a,[{'text':a[:-4]}])
    assert result['status']=='scored'
    assert len(result['segmentation']['units'])==2
    assert result['review_required']


def test_cannot_omit_extra_false_sentence():
    a='提前三天申请。经理当天批准。'
    args=inputs(a,'提前三天申请。')
    args[0]['units'].pop()
    with pytest.raises(ValueError,match='Every answer unit'):
        judge_v5.calculate(*args,a,[{'text':'提前三天申请。'}])


def test_added_unsupported_unit_lowers_score():
    a='提前三天申请。经理当天批准。'
    args=inputs(a,'提前三天申请。')
    args[0]['units'][1].update(verdict='unsupported',evidence=[],reason='原文没有当天批准承诺。')
    result=judge_v5.calculate(*args,a,[{'text':'提前三天申请。'}])
    assert result['faithfulness']['score']==.5


def test_fabricated_evidence_rejected():
    a='提前三天申请。'
    args=inputs(a,a)
    args[0]['units'][0]['evidence'][0]['quote']='提前一天'
    with pytest.raises(ValueError,match='Evidence quote'):
        judge_v5.calculate(*args,a,[{'text':a}])


def test_non_source_heading_not_discarded():
    _, units, exclusions=judge_v5.segment('保证通过\n\n提前三天申请。',[{'text':'提前三天申请。'}])
    assert '保证通过' in units and not exclusions


@pytest.mark.parametrize('relation,compatibility,expected',[
    ('same','incompatible','unknown'),
    ('general_and_special','incompatible','scored'),
    ('different','incompatible','scored'),
    ('same','compatible','scored'),
])
def test_source_scope_is_structured_not_inferred_from_reason(relation,compatibility,expected):
    context='一般设备十天检修。精密设备三天检修。'
    answer='精密设备三天检修。'
    facts,topical,check=inputs(answer,context)
    check['candidates']=[{'left':{'context_index':0,'quote':'一般设备十天检修。'},'right':{'context_index':0,'quote':answer},
        'scope_relation':relation,'compatibility':compatibility,'priority':'none','reason':'根据完整适用范围核对两项规定。'}]
    result=judge_v5.calculate(facts,topical,check,answer,[{'text':context}])
    assert result['status']==expected


def test_unclear_scope_stays_unknown():
    context='设备十天检修。另一规定为三天。'
    facts,topical,check=inputs('设备十天检修。',context)
    check['candidates']=[{'left':{'context_index':0,'quote':'设备十天检修。'},'right':{'context_index':0,'quote':'另一规定为三天。'},
        'scope_relation':'unclear','compatibility':'unclear','priority':'none','reason':'无法确认是否为同一设备。'}]
    with pytest.raises(ValueError,match='Unresolved source scope'):
        judge_v5.calculate(facts,topical,check,'设备十天检修。',[{'text':context}])


def test_new_version_does_not_bypass_human_gate():
    snap={'gate':{'enabled':True,'policy':'unified_v2','thresholds':{'recall':.9,'faithfulness':.95,'relevancy':.9},'minimum_scored_samples':30},'judge':{'prompt_version':judge_v5.VERSION}}
    summary={'count':40,'scored_count':40,'judge_scored_count':40,'recall':1,'precision':1,'faithfulness':1,'relevancy':1,'zero_faithfulness_count':0}
    verdict=gate.evaluate(snap,summary,'completed')
    assert verdict['status']!='pass'
    assert verdict['machine_status']=='pass'
    assert verdict['release_status']=='pending_human_review'
    blocked=gate.evaluate(snap,{**summary,'judge_unknown_count':1},'completed_with_errors')
    assert blocked.get('machine_status')!='pass'
