"""基于已授权 HR 原文编题；先落盘冻结，再调用真实服务，不按分数筛题。"""
import sys, json, hashlib
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.schemas import CaseIn

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT.parent / 'group2/brain-of-ask-and-answer/brain-of-ask-and-answer/mock/chunks.json'
raw = SOURCE.read_bytes()
chunks = {c['chunk_id']: c for c in json.loads(raw) if c['kb_id'] == 'hr'}
rows = []
def add(key, question, answer, scenario='positive', previous=''):
    keys = key.split(',') if key else []
    evidence = [chunks[k] for k in keys]
    rows.append(CaseIn(external_id=f'HR-A-{len(rows)+1:03}', question=question,
        ground_truth=answer, references=[{'doc_id': c['doc_id'], 'chunk_id': c['chunk_id']} for c in evidence],
        evidence_preview=evidence, scenario=scenario, expected_refusal=scenario=='refusal',
        previous_question=previous, history=[{'role':'user','content':previous}] if previous else [],
        rationale='依据当前授权 HR 样例库原文。事实组：'+(key or '库内缺失信息')+'。生成金标待独立业务复核；不得把同源题当独立业务覆盖。'
    ).model_dump())

DATA = {
'hr-2': [
('正常工作日每天应打卡几次，分别在什么时候？','每天两次，上班一次、下班一次。'),
('当月漏打卡第3次，按什么流程可以不计异常？','本人在 OA 提交补卡申请，主管审批后不计异常。'),
('同一个月发生第4次漏打卡时如何处理？','从第4次起，每次按迟到处理。')],
'hr-8': [
('累计工作刚满1年，法定年休假有多少天？','5天。'),
('累计工作9年，法定年休假有多少天？','5天。'),
('累计工作刚满10年，法定年休假有多少天？','10天。'),
('累计工作19年，法定年休假有多少天？','10天。'),
('累计工作刚满20年，法定年休假有多少天？','15天。'),
('核算法定年休假的累计工作年限，能否计入其他单位的经历，需要什么证明？','包含其他单位的工作年限，以社保缴纳记录或离职证明为准。')],
'hr-9': [
('在本公司司龄刚满1年，可额外增加多少福利年假？','2天。'),
('在本公司司龄刚满3年，可额外增加多少福利年假？','4天。'),
('在本公司司龄刚满5年，可额外增加多少福利年假？','6天。'),
('福利年假与法定年休假是否合并使用？','合并使用。'),
('当年没休完的福利年假能否跨年结转或折算工资？','不能。福利年假当年有效，不跨年结转，也不折算工资。')],
'hr-10': [
('申请病假需要哪一级医院的什么材料？','二级及以上医院的病假条与挂号记录。'),
('当年病假累计恰好10天时，工资按什么标准计发？','按基本工资的80%计发。'),
('当年病假超过10天的部分，工资按什么标准计发？','按当地最低工资标准的80%计发。'),
('连续病假16天后，返岗前须提交什么？','须提交复工证明后方可返岗。'),
('医疗期根据什么核定，医疗期内公司能否解除劳动合同？','按国家规定根据工龄核定；医疗期内公司不解除劳动合同。')],
'hr-12': [
('依法登记结婚后，公司婚假共有多少天，由哪两部分组成？','13天，含国家规定3天与地方奖励10天。'),
('婚假天数是否包含双休日与法定节假日？','包含双休日与法定节假日。'),
('婚假最迟应在领证后多长时间内休完，能否分次休？','领证之日起12个月内一次性休完，逾期作废。')],
'hr-14': [
('子女未满3周岁时，夫妻双方各自每年有多少育儿假？','每人每年10天。'),
('育儿假期间如何发工资，当年没休能否结转？','按出勤发放工资；当年不休不结转。')],
'hr-17': [
('一般情况下，所有假期通过哪个系统提交申请？','OA系统。'),
('紧急情况来不及提交请假申请，应先通知谁，何时补交？','可先电话通知直属主管，返岗后1个工作日内补交申请。'),
('紧急请假返岗后逾期未补交申请，按什么处理？','按旷工处理。')],
'hr-18': [
('请假恰好1天，由谁审批？','直属主管审批。'),
('请假恰好3天，由谁审批？','部门负责人审批。'),
('请假恰好10天，由谁审批？','分管副总审批。'),
('请假11天，由谁审批？','总经理审批。'),
('产假、工伤假采用什么审批和备案流程？','部门负责人审批后报人力资源部备案。')],
'hr-19': [
('年休假原则上须提前多少个工作日申请？','5个工作日。'),
('安排年休假应避开什么时期，同部门同期休假人数比例上限是多少？','避开生产高峰期与项目关键节点；不超过部门人数的30%。')],
'book-7': [
('普通岗位试用期工资相对转正工资的比例和最低保障是什么？','转正工资的80%，且不低于公司所在地最低工资标准。'),
('研发岗位试用期工资为转正工资的多少？','90%。')],
'book-9': [
('试用期内员工离职须提前多久，以什么形式通知？','提前3日，以书面形式通知。'),
('正式员工离职须提前多久，以什么形式通知？','提前30日，以书面形式通知。')]
}
for key, items in DATA.items():
    for q,a in items: add(key,q,a)
for key,q,a in [
('hr-8,hr-9','累计工作满10年且在本公司司龄满3年，法定年休假和福利年假分别多少天，合计多少天？','法定年休假10天，福利年假4天，合计14天。'),
('hr-8,hr-9','累计工作满20年且本公司司龄满5年，法定年休假和福利年假分别多少天，合计多少天？','法定年休假15天，福利年假6天，合计21天。'),
('hr-17,hr-18','员工紧急请假2天，返岗后什么时候补交申请，由谁审批？','返岗后1个工作日内补交OA申请，由部门负责人审批；紧急情况可先电话通知直属主管。'),
('hr-18,hr-19','计划申请5天年休假，原则上提前多久申请，由谁审批？','原则上提前5个工作日申请，由分管副总审批。'),
('book-7,book-9','研发岗位试用期员工的工资比例是多少，试用期离职需提前多久书面通知？','工资为转正工资的90%；离职提前3日书面通知。')]: add(key,q,a,'multihop')
for q in ['公司OA系统的登录网址是什么？','公司人力资源部的联系电话是多少？','公司员工生日购物券金额是多少？','公司员工住宿补贴每月多少元？','陪产假有多少天？','丧假可以请多少天？']:
    add('',q,'当前授权HR知识库未提供该信息，应明确说明无依据，不能编造具体规定。','refusal')
for key,prev,q,a in [
('hr-12','公司婚假有多少天？','这个假包含周末吗？','包含双休日与法定节假日。'),
('hr-14','育儿假每年有多少天？','这个假当年没休能结转吗？','不能，当年不休不结转。'),
('book-9','正式员工离职需要提前多久通知？','那试用期呢？','试用期内离职提前3日以书面形式通知。')]: add(key,q,a,'coreference',prev)

out=ROOT/'data/exports/HR原文验收题集'
out.mkdir(parents=True,exist_ok=True)
assert len({x['question'] for x in rows})==len(rows)
digest=hashlib.sha256(raw).hexdigest()
(out/'cases.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
lines=['# HR 原文验收题集','',f'原文 SHA256：{digest}',f'共 {len(rows)} 题。覆盖 {len(DATA)} 个原文片段；同片段问题存在相关性，不等于独立生产样本。','生成金标待独立业务复核。保留所有题目、错误和未知；不承诺门禁通过。','']
for r in rows:
    lines += [f"## {r['external_id']} · {r['scenario']}",r['question'],f"参考答案：{r['ground_truth']}",f"前问：{r['previous_question']}" if r['previous_question'] else '',*['证据 '+c['chunk_id']+'：'+c['text'] for c in r['evidence_preview']], '']
(out/'题目与证据.md').write_text('\n\n'.join(lines),encoding='utf-8')
if '--install' in sys.argv:
    import httpx
    from sqlalchemy import select
    from app.db import Session,User
    from app.security import token_for
    with Session() as db: token=token_for(db.scalar(select(User).where(User.role=='admin')))
    with httpx.Client(base_url='http://127.0.0.1:8020',headers={'Authorization':'Bearer '+token},trust_env=False,timeout=120) as client:
        def post(path,body):
            r=client.post(path,json=body)
            if r.is_error: raise RuntimeError(f'{r.status_code}: {r.text[:800]}')
            return r.json()
        name='HR 制度 · 原文验收题集 v1'
        existing=client.get('/api/datasets').json()
        if any(d['name']==name for d in existing): raise RuntimeError('题集已存在，停止重复导入')
        d=post('/api/datasets',{'name':name,'kb_id':'hr','description':'覆盖11片段的事实、边界、多跳、指代和拒答。AI生成金标待业务复核；本地样例不代表生产验收。','corpus_revision':'hr-mock-sha256:'+digest})
        for r in rows: post(f"/api/datasets/{d['id']}/cases",r)
        v=post(f"/api/datasets/{d['id']}/versions",{'label':'原文题目预先冻结v1'})
        task=post('/api/evaluations',{'dataset_id':d['id'],'version_id':v['id'],'top_k':5,'rerank_enabled':True,'brain_version':'group2-v1.2.0-local-extract','index_revision':'hr-mock-sha256:'+digest,'judge_enabled':True,'acknowledge_fixture':False})
        receipt={'dataset_id':d['id'],'version_id':v['id'],'task_id':task['task_id'],'case_count':len(rows),'source_sha256':digest}
        (out/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(receipt))
else: print(json.dumps({'case_count':len(rows),'output':str(out)},ensure_ascii=False))
