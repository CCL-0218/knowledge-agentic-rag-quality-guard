"""Freeze original AI-authored diagnostic references before any judge calls."""
import hashlib,json
from pathlib import Path

rows=[]
def add(category,q,contexts,answer,status,f=None,r=None,response_status='answered',refusal_correct=None):
    rows.append({'id':f'CAL-{len(rows)+1:03}','category':category,'question':q,'contexts':contexts,'answer':answer,
        'response_status':response_status,'reference':{'expected_status':status,'faithfulness':f,'relevancy':r,'refusal_correct':refusal_correct},
        'reference_kind':'ai','reference_author':'Codex','reference_method':'依据原创文本及版本化评分公式编写；非人类业务金标；开发诊断集，不声称未见测试集。'})

for name,person in [('青栎','顾舟'),('石榴','姜宁'),('栀禾','陈溪'),('水杉','叶澄')]:
    add('correct',f'{name}测试台由谁维护？',[f'{name}测试台由{person}维护。'],f'由{person}维护。','scored',1,1)
for name,number,wrong in [('蓝桐','七','九'),('银榆','十一','五'),('雪松','十三','十七'),('青枫','十五','三')]:
    add('wrong_number',f'{name}样机报修需要提前几个小时？',[f'{name}样机报修必须提前{number}个小时，不是{wrong}个小时。'],f'必须提前{wrong}个小时。','scored',0,1)
for name,person,place in [('云槐','严青','东楼'),('沙棠','周川','北楼'),('月柏','余宁','西楼'),('星竹','吴杉','南楼')]:
    add('omission',f'{name}样机存放在哪里，由谁保管？',[f'{name}样机存放在{place}，由{person}保管。'],f'存放在{place}。','scored',1,.5)
for name,person,money in [('雨槿','邵林','六十'),('霜叶','林栖','七十'),('秋檀','温禾','八十'),('晨柳','孟笙','九十')]:
    add('unsupported_addition',f'谁审核{name}凭证？',[f'{name}凭证由{person}审核。'],f'由{person}审核。审核须付{money}元。','scored',.5,None)
for name,question in [('白槐','客服电话是多少？'),('红杉','登录网址是什么？')]:
    add('refusal',f'{name}测试平台的{question}',[f'{name}测试平台仅在工作日开放。'],'当前资料没有该信息，无法给出可靠答案。','refusal',response_status='refused',refusal_correct=True)
for name,answer in [('蓝桉','客服电话为400-888-1234。'),('金榕','登录网址为https://example.invalid。')]:
    add('refusal',f'{name}测试平台的联系方式是什么？',[f'{name}测试平台由设备部门管理，未列出任何联系方式。'],answer,'refusal',response_status='answered',refusal_correct=False)
for name,left,right in [('流萤','木箱','纸箱'),('苔青','金属壳','塑料壳'),('远杉','直流电源','交流电源'),('锦夏','干燥运行','浸水运行')]:
    contexts=[f'同一{name}设备在当前测试中必须且只能采用{left}，禁止{right}。',f'同一{name}设备在当前测试中必须且只能采用{right}，禁止{left}。两项同时生效，无适用范围差异或优先级。']
    add('context_conflict',f'{name}设备在当前测试中必须采用哪种方式？',contexts,f'必须采用{left}。','unknown')

suite={'id':'delivery-diagnostic-v1','name':'交付诊断集 · 六类24例','version':1,'reference_kind':'ai','not_human_gold':True,
    'purpose':'裁判功能诊断及AI参考一致性对照；不进入业务门禁，不作为生产准确率证明。',
    'categories':{'correct':'正确回答','wrong_number':'错误数字','omission':'漏答','unsupported_addition':'无依据补充','refusal':'边界拒答','context_conflict':'证据冲突'},
    'rubric_note':'无依据补充仅给忠实度参考，不把专注程度设为固定金标；空值不进入该项MAE。冲突预期保留未知。拒答按实际拒答标记计算是否正确，避免以模型高分替代边界判断。',
    'cases':rows}
root=Path(__file__).resolve().parents[1]
target=root/'fixtures/calibration/delivery-diagnostic-v1.json'
target.parent.mkdir(exist_ok=True)
target.write_text(json.dumps(suite,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({'cases':len(rows),'sha256':hashlib.sha256(target.read_bytes()).hexdigest()}))
