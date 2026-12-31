"""Build a source-grounded draft benchmark from the user's files.rar.

Source-evidence IDs are original-text locators, NOT upstream retrieval chunk IDs.
Every quote is validated against extracted text and its exact character offsets.
"""
import csv
import hashlib
import io
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.schemas import CaseIn
from app.transfers import export_content

INPUT = ROOT.parent / "_review/archive-contents.json"
ORIGINALS = ROOT.parent / "_review/files-rar/files"
OUTPUT = ROOT / "corpora/guanglian-v1"
OUTPUT.mkdir(parents=True, exist_ok=True)
docs = json.loads(INPUT.read_text(encoding="utf8"))
names = {d["name"]: d for d in docs}
ALIASES = {
    "product": "GTE-3000系列产品技术手册.md", "fault": "GTE系列故障代码速查表.xlsx",
    "ops": "GTE系列现场安装与维护作业指导书.docx", "security": "信息安全与数据保护管理规范.md",
    "employee": "员工手册.md", "warranty": "售后服务政策与质量保证条款.pdf",
    "firmware": "固件升级与版本发布说明.txt", "spares": "备件供应与退换货说明.txt",
    "faq": "客户常见问题解答.md", "finance": "差旅与费用报销管理制度.docx", "attendance": "考勤与请假管理办法.txt",
}
catalog = []
for alias, name in ALIASES.items():
    doc = names[name]
    code = re.search(r"GL-[A-Z]+-\d{4}-\d+", doc["text"])
    version = re.search(r"版本[：:]\s*(V[\d.]+)", doc["text"])
    doc["source_id"] = code.group() if code else "GTE-FAULT-LOOKUP"
    doc["version"] = version.group(1) if version else "source-file-v1"
    original = ORIGINALS / name
    out_original = OUTPUT / "originals" / name
    out_original.parent.mkdir(exist_ok=True)
    shutil.copy2(original, out_original)
    text_file = f"texts/{doc['source_id']}.txt"
    (OUTPUT / "texts").mkdir(exist_ok=True)
    (OUTPUT / text_file).write_text(doc["text"], encoding="utf8")
    upload_name = name if original.suffix != ".xlsx" else original.stem + ".md"
    (OUTPUT / "ingestion").mkdir(exist_ok=True)
    if original.suffix == ".xlsx":
        sections = ["# GTE系列故障代码速查表", "原始文件：" + name, "转换说明：仅格式转换，保留两个工作表的全部行列。"]
        for sheet in doc["sheets"]:
            sections.append("\n## " + sheet["name"])
            rows = sheet["rows"]
            for i, row in enumerate(rows):
                sections.append("| " + " | ".join(str(v).replace("|", "\\|") if v is not None else "" for v in row) + " |")
                if i == 0:
                    sections.append("| " + " | ".join("---" for _ in row) + " |")
        (OUTPUT / "ingestion" / upload_name).write_text("\n\n".join(sections), encoding="utf8")
    else:
        shutil.copy2(original, OUTPUT / "ingestion" / upload_name)
    catalog.append({"source_id": doc["source_id"], "filename": name, "version": doc["version"],
                    "sha256": hashlib.sha256(original.read_bytes()).hexdigest(), "text_sha256": hashlib.sha256(doc["text"].encode()).hexdigest(),
                    "text_file": text_file, "upload_filename": upload_name, "characters": len(doc["text"]),
                    "page_count": doc.get("page_count"), "sheet_names": [s["name"] for s in doc.get("sheets", [])]})


def evidence(alias, needle, location):
    doc = names[ALIASES[alias]]
    positions = [i for i, c in enumerate(doc["text"]) if not c.isspace()]
    normalized = "".join(doc["text"][i] for i in positions)
    query = re.sub(r"\s+", "", needle)
    offset = normalized.find(query)
    if offset < 0:
        raise ValueError(f"Source quote not found: {alias}: {needle}")
    start, end = positions[offset], positions[offset + len(query) - 1] + 1
    quote = doc["text"][start:end]
    id = hashlib.sha256(f"{doc['source_id']}:{start}:{end}:{quote}".encode()).hexdigest()[:16]
    return {"evidence_id": "source-" + id, "source_id": doc["source_id"], "source_file": doc["name"],
            "source_version": doc["version"], "location": location, "quote": quote,
            "start_offset": start, "end_offset": end}


E = {}
def ev(key, alias, needle, location):
    E[key] = evidence(alias, needle, location)

ev("points", "product", "一台 GTE-3000 最多可配置 2000 个采集点位，GTE-3000S 为 5000 个，GTE-3000Pro 为 20000 个。", "第4节 协议支持与点位上限")
ev("onnx", "product", "模型推理支持 ONNX 格式，模型文件不超过 200MB。", "第6节 边缘计算")
ev("voltage", "product", "输入电压 | DC 9V ~ 36V，标配 24V 电源适配器", "第2节 环境参数表")
ev("cycle", "product", "采集周期最小 100ms，最大 3600s。", "第5节 采集与上报机制")
ev("cache", "product", "断网时数据进入本地缓存，GTE-3000 缓存容量为 10 万条，GTE-3000S 为 50 万条，GTE-3000Pro 为 500 万条。网络恢复后按时间顺序补传，补传速率默认限制为 200 条/秒，避免瞬间冲垮上层系统。缓存写满后按先进先出丢弃最旧的数据。", "第5节 断网缓存与补传")
ev("temp", "product", "工作温度 | -20℃ ~ +70℃", "第2节 环境参数表")
ev("employee-pay", "employee", "第七条 试用期工资为转正工资的 80%，且不低于公司所在地最低工资标准。研发岗位试用期工资为转正工资的 90%。", "第七条 试用期工资")
ev("resign", "employee", "第九条 试用期内员工离职提前 3 日以书面形式通知；正式员工离职提前 30 日以书面形式通知。", "第九条 离职通知")
ev("onsite", "employee", "现场驻场补贴：客户现场连续驻场满 5 个工作日的，每日 150 元", "第十七条 补贴项目")
ev("elastic", "employee", "第十二条 弹性工作：研发、设计、产品岗位可申请弹性上下班，上班时间在 8:30 至 10:00 之间自行选择，当日工作满 8 小时即可。核心工作时间为 10:00 至 16:00，此时段内不得擅自离岗。", "第十二条 弹性工作")
ev("paternity", "attendance", "男员工享受陪产假 15 天，须在配偶生育之日起 3 个月内休完。", "第十三条 产假与陪产假")
ev("annual", "attendance", "员工累计工作满 1 年不满 10 年的，年休假 5 天；满 10 年不满 20 年的，年休假 10 天；满 20 年的，年休假 15 天。", "第八条 法定年休假")
ev("welfare", "attendance", "在本公司司龄满 1 年的，额外增加福利年假 2 天；司龄满 3 年增加 4 天；司龄满 5 年增加 6 天。福利年假与法定年休假合并使用，当年有效，不跨年结转，也不折算工资。", "第九条 公司福利年假")
ev("punch", "attendance", "第二条 每日打卡两次：上班一次，下班一次。漏打卡当月不超过 3 次的，由本人在 OA 提交补卡申请，主管审批后不计异常；超过 3 次的，从第 4 次起每次按迟到处理。", "第二条 补卡")
ev("leave-notice", "attendance", "第十九条 年休假原则上须提前 5 个工作日申请，避开生产高峰期与项目关键节点。同一部门同期休假人数不超过部门人数的 30%。", "第十九条 年休假申请")
ev("elastic-check", "attendance", "第七条 弹性工作岗位按员工手册第十二条执行，打卡记录仅统计当日工时是否满 8 小时，不单独计迟到。核心时段 10:00 至 16:00 无故缺勤的，按早退或旷工处理。", "第七条 弹性岗位考勤")
ev("expense-time", "finance", "第八条 报销时限：费用发生后 30 日内提交报销单，跨年度费用最迟在次年 1 月 15 日前提交，逾期不予受理。", "第八条 报销时限")
ev("expense-approve", "finance", "5000 元至 30000 元 | 总经理", "第十条 报销审批权限表")
ev("hotel", "finance", "第六条 住宿标准（每人每晚，含税）：\n城市类别 | 普通员工 | 经理/主管 | 总监及以上\n一类城市（北上广深） | 500 元 | 700 元 | 1000 元", "第六条 住宿标准表；含列标题")
ev("advance", "finance", "第十二条 借款管理：单笔预借款不超过预计费用的 80%，出差结束后 10 个工作日内核销。前次借款未核销的，不得再次借款。", "第十二条 出差借款")
ev("payday", "finance", "第十一条 付款周期：每月 10 日、25 日为固定付款日。报销单在付款日前 3 个工作日完成财务审核的，纳入本期付款，否则顺延至下一期。", "第十一条 付款周期")
ev("travel-onsite", "finance", "客户现场连续驻场满 5 个工作日的，另按员工手册第十七条发放驻场补贴。", "第七条 出差补贴的驻场引用")
ev("secret", "security", "**绝密**：核心源代码、固件签名私钥、未公开的产品设计图纸、并购与融资材料。仅限授权名单内人员访问，访问全程留痕。", "第四条 信息资产分级")
ev("password", "security", "第八条 密码要求：长度不少于 12 位，包含大写字母、小写字母、数字、特殊字符四类中的至少三类，不得使用姓名、生日、工号、连续字符。密码每 90 天强制更换，新密码不得与前 5 次重复。", "第八条 密码要求")
ev("backups", "security", "第十九条 数据备份：核心业务系统每日增量备份、每周全量备份，备份数据异地保存，保留期不少于 6 个月。信息技术部每半年做一次恢复演练，验证备份可用性。", "第十九条 数据备份")
ev("incident", "security", "第三十条 发现以下情形应在 1 小时内报告信息技术部：账号异常登录、终端感染病毒或勒索软件、机密文件外泄、设备或存储介质丢失、收到可疑钓鱼邮件并已点击。", "第三十条 安全事件报告")
ev("data-export", "security", "第十七条 客户现场的点位配置文件、运行日志属于机密资产，导出后须存放在公司指定的加密存储空间，禁止存放在个人网盘、个人邮箱、微信文件传输助手。", "第十七条 导出数据管理")
ev("warranty", "warranty", "GTE-3000、GTE-3000S、GTE-3000Pro 整机质量保证期为自出厂之日起 24 个月。质保期以设备铭牌标注的出厂日期为准。", "第1页 第二条第一项")
ev("accessories", "warranty", "电源适配器、天线、端子、导轨卡扣等配件的保修期为 12 个月。", "第1页 第二条第三项")
ev("independent-spare", "warranty", "单独采购的备件自签收之日起保修 6 个月", "第1页 第二条第四项")
ev("replacement", "warranty", "质保期内经两次维修仍未解决同一故障的，客户可申请换货，换新设备的质保期按原设备剩余质保期计算，剩余不足 3 个月的按 3 个月计。", "第1页 第二条第五项")
ev("spare-price", "spares", "GTE-3000S 主板                   1860", "第二节 备件参考价格表；含税单位元")
ev("spare-delivery", "spares", "常备备件：付款后 2 个工作日内发货。", "第三节 备件供应周期")
ev("spare-warranty", "spares", "单独购买的备件自签收之日起保修 6 个月，随整机维修更换的备件跟随整机剩余质保期，剩余不足 3 个月的按 3 个月计。", "第八节 备件质保问答")
ev("disassemble", "spares", "质保期内自行拆机会导致失去保修资格。质保期外可以购买主板自行更换，但更换后设备不再享有整机质保，仅备件本身享有 6 个月保修。", "第八节 自行更换主板问答")
ev("upgrade", "firmware", "主版本号不同的固件不能直接升级，例如 2.x 升 3.x 必须先升到 2.9.20 过渡版本，再升 3.0.0，跳版升级会导致配置文件无法解析，设备启动后点位全部丢失。", "第一节 固件升级路径")
ev("stable", "firmware", "3.2.14-r5   稳定版，2024 年 9 月发布，推荐生产环境使用", "第二节 资料发布时的在维版本")
ev("feature-release", "firmware", "3.3.6-r2    功能版，2024 年 12 月发布，新增 5G 双卡双待和 MQTT 5.0 支持", "第二节 功能版说明")
ev("ground", "ops", "PE 必须接柜体接地排，接地电阻不大于 4Ω。", "第2节 安装步骤第3步")
ev("wireless", "ops", "4G/5G 接入需确认现场信号强度不低于 -95dBm。", "第1节 作业前准备")
ev("accept-voltage", "ops", "供电电压 | 端子处实测 22V 至 26V | 万用表测量", "第3节 调试与验收标准表")
ev("maintenance", "ops", "月度维护：检查指示灯状态、查看 Web 界面的 CPU 与内存占用是否长期高于 80%、检查存储剩余空间是否低于 20%、导出并归档运行日志。", "第4节 日常维护")
ev("timeout-code", "fault", "ERR-3011 | RS485 通信超时 | 警告 | 同一从站连续 5 个采集周期无响应", "工作表 故障代码；ERR-3011 行")
ev("tls", "fault", "ERR-6008 | TLS 握手失败 | 严重 | 证书校验不通过或时间不同步 | 检查证书有效期与 CA 链，核对设备系统时间偏差是否超过 5 分钟", "工作表 故障代码；ERR-6008 行")
ev("5021", "fault", "ERR-5021 | 点位配置与协议栈不兼容 | 严重 | 加载点位配置时字段解析失败 | 多见于跨大版本升级固件之后，回退固件后按过渡版本重新升级", "工作表 故障代码；ERR-5021 行")
ev("overheat", "fault", "ERR-1005 | 机内温度过高 | 警告 | 主板温度传感器读数超过 85℃", "工作表 故障代码；ERR-1005 行")
ev("memory", "fault", "ERR-7009 | 边缘推理内存不足 | 严重 | 同时运行的模型占用内存超过阈值 | 减少同时运行的模型数量，单设备建议不超过 3 个", "工作表 故障代码；ERR-7009 行")
ev("shipment", "faq", "GTE-3000Pro 及定制配置为订单式生产，交货周期为 15 个工作日。批量订单超过 100 台的，交货周期另行确认。", "Q1 订购与交付")
ev("trial", "faq", "意向客户可申请 30 天试用，需提交试用申请单并由销售经理审批。试用期内设备所有权归公司，试用结束后 7 日内返还或转为采购。", "Q3 试用")
ev("model-reboot", "faq", "GTE-3000Pro 同时运行超过 3 个模型时可能触发内存保护，减少模型数量。", "Q15 设备频繁重启")
ev("repair-info", "faq", "报修时请提供设备序列号（SN）、故障现象描述、故障发生时间、现场照片或日志文件。", "Q7 报修材料")

cases = []
def add(question, answer, keys, scenario="positive", previous="", rationale=""):
    selected = [E[key] for key in keys]
    row = CaseIn(external_id=f"GL{len(cases)+1:03}", question=question, ground_truth=answer,
                 references=[], reference_chunk_ids=[], scenario=scenario, expected_refusal=scenario=="refusal",
                 previous_question=previous, history=[{"role":"user","content":previous}] if previous else [],
                 rationale=rationale or "依据所列原文作答；原文定位编号不是第一组的检索片段 ID。",
                 source_corpus_id="guanglian-v1", reference_status="source_only", source_evidence=selected)
    cases.append(row.model_dump())

# Forty answerable, single-hop questions, spanning all eleven documents.
for q,a,k in [
 ("GTE-3000S 最多支持多少个采集点位？","5000 个。","points"),
 ("GTE-3000Pro 支持的推理模型格式和文件大小上限是什么？","ONNX 格式，文件不超过 200MB。","onnx"),
 ("GTE-3000 系列输入电压范围和标配电源是多少？","DC 9V 至 36V，标配 24V 电源适配器。","voltage"),
 ("GTE 系列采集周期最小和最大分别是多少？","最小 100ms，最大 3600s。","cycle"),
 ("GTE-3000Pro 断网缓存容量是多少？","500 万条。","cache"),
 ("GTE 系列网络恢复后的默认补传速率是多少？","默认限制为每秒 200 条。","cache"),
 ("研发岗位试用期工资为转正工资的多少？","90%。","employee-pay"),
 ("正式员工离职应提前多久、以什么形式通知？","提前 30 日，以书面形式通知。","resign"),
 ("客户现场连续驻场满五个工作日的补贴标准是多少？","每日 150 元。","onsite"),
 ("弹性工作岗位的核心工作时间是什么？","10:00 至 16:00，此时段不得擅自离岗。","elastic"),
 ("按照这份考勤办法，男员工陪产假有多少天、须在何时休完？","15 天，须在配偶生育之日起 3 个月内休完。","paternity"),
 ("累计工作满二十年的员工，法定年休假是多少天？","15 天。","annual"),
 ("公司司龄满三年的福利年假多少天，能否跨年结转？","额外增加 4 天，当年有效，不能跨年结转。","welfare"),
 ("当月第四次漏打卡，按什么情况处理？","从第 4 次起，每次按迟到处理。","punch"),
 ("年休假原则上需要提前几个工作日申请？","提前 5 个工作日，并避开生产高峰与项目关键节点。","leave-notice"),
 ("普通费用应在发生后多久提交报销？跨年费用截止到何时？","费用发生后 30 日内；跨年费用须在次年 1 月 15 日前提交。","expense-time"),
 ("一笔六千元的报销由谁审批？","总经理。","expense-approve"),
 ("普通员工在北上广深的每晚住宿报销标准是多少？","每人每晚 500 元，含税。","hotel"),
 ("出差预借款最多可占预计费用多少，何时核销？","不超过预计费用的 80%，出差结束后 10 个工作日内核销。","advance"),
 ("报销固定付款日是哪两天，纳入本期付款需要提前多久完成审核？","每月 10 日和 25 日；在付款日前 3 个工作日完成财务审核。","payday"),
 ("固件签名私钥在该公司的信息资产分级中属于哪一级？","绝密。","secret"),
 ("公司信息系统密码最少多长、多久更换一次？","不少于 12 位，每 90 天强制更换。","password"),
 ("核心业务系统的备份频率和最短保留期是什么？","每日增量、每周全量，异地保存，保留不少于 6 个月。","backups"),
 ("发现账号异常登录后应在多久内报告哪个部门？","1 小时内报告信息技术部。","incident"),
 ("GTE-3000S 整机默认质保多长，从哪个日期计算？","自出厂之日起 24 个月，以设备铭牌标注的出厂日期为准。","warranty"),
 ("电源适配器和天线等配件保修多长？","12 个月。","accessories"),
 ("质保期内同一故障两次维修仍未解决，能否换货？剩余质保不足三个月怎么办？","可申请换货；新设备按原剩余质保计算，不足 3 个月按 3 个月计。","replacement"),
 ("资料中的 GTE-3000S 主板含税参考价格是多少？","1860 元，为资料中的参考价。","spare-price"),
 ("常备备件在付款后多久发货？","付款后 2 个工作日内。","spare-delivery"),
 ("单独购买的备件保修多久，从何时起算？","自签收之日起 6 个月。","spare-warranty"),
 ("固件从 2.x 升到 3.x 能直接跳版吗？应经过哪些版本？","不能直接升级；先升到 2.9.20 过渡版本，再升 3.0.0。","upgrade"),
 ("该固件说明在发布时推荐生产使用的稳定版是哪一个？","3.2.14-r5；这是所给资料发布时的推荐，不代表现在的最新版本。","stable"),
 ("固件 3.3.6-r2 功能版新增了哪两项说明中的功能？","5G 双卡双待和 MQTT 5.0 支持。","feature-release"),
 ("现场安装 PE 接地电阻应不大于多少？","不大于 4Ω。","ground"),
 ("无线型号安装前，4G/5G 信号强度应达到什么要求？","不低于 -95dBm。","wireless"),
 ("安装验收时，端子处实测供电电压合格范围是多少？","22V 至 26V，使用万用表测量。","accept-voltage"),
 ("ERR-3011 的名称及触发条件是什么？","RS485 通信超时；同一从站连续 5 个采集周期无响应。","timeout-code"),
 ("排查 ERR-6008 时，应检查设备系统时间偏差是否超过多少？","5 分钟，同时检查证书有效期与 CA 链。","tls"),
 ("GTE-3000Pro 及定制配置的一般交货周期是多少？","15 个工作日；超过 100 台的批量订单另行确认。","shipment"),
 ("意向客户能申请多久试用，试用结束后多久返还或转采购？","可申请 30 天试用，需销售经理审批；结束后 7 日内返还或转为采购。","trial"),
]: add(q,a,[k])

# Twelve questions that explicitly require combining distinct documents.
for q,a,keys,why in [
 ("驻场满五个工作日后，差旅制度引用员工手册的额外补贴标准是多少？","另发驻场补贴，每日 150 元。",["travel-onsite","onsite"],"差旅条款指向员工手册第十七条，需跨文档定位金额。"),
 ("设备跨大版本升级后出现 ERR-5021，含义是什么，应按什么具体版本路径修复？","表示点位配置与协议栈不兼容；回退升级前固件，走 2.9.20 过渡版本再升 3.0.0。",["5021","upgrade"],"故障表给出原因，固件说明提供具体过渡版本。"),
 ("产品允许的供电范围和现场验收实测合格范围分别是多少，能否混为一个标准？","产品输入范围 DC 9V 至 36V；现场验收实测 22V 至 26V，二者用途不同。",["voltage","accept-voltage"],"区分产品允许范围与项目验收标准。"),
 ("产品工作温度上限和 ERR-1005 的触发温度分别是多少，测量对象是否相同？","产品工作温度上限为环境 +70℃；ERR-1005 是主板传感器超过 85℃，不是同一测量对象。",["temp","overheat"],"需区分环境温度与主板温度。"),
 ("GTE-3000Pro 频繁重启且报 ERR-7009，可能原因和模型数量建议是什么？","可能是同时运行模型过多触发内存保护；减少模型，单设备建议不超过 3 个。",["model-reboot","memory"],"FAQ 关联重启现象，故障表提供代码原因与建议。"),
 ("月度维护导出的客户现场运行日志应如何存放，能放个人网盘吗？","应按月导出归档；作为机密资产存放于公司指定加密存储空间，不能放个人网盘。",["maintenance","data-export"],"结合维护动作和数据保护要求。"),
 ("弹性岗位能否只要当日工作满八小时就忽略核心时段考勤？","不能；核心时间为 10:00 至 16:00，该时段无故缺勤按早退或旷工处理。",["elastic","elastic-check"],"员工手册给出弹性工时，考勤办法给出核心时段处理。"),
 ("客户申报 ERR-6008，应提供哪些报修材料，同时技术人员优先检查什么？","提供 SN、故障现象与发生时间、现场照片或日志；检查证书有效期、CA 链及系统时间偏差是否超过 5 分钟。",["repair-info","tls"],"结合服务受理材料和故障代码处理。"),
 ("GTE-3000S 购买一块单独备件主板，资料参考价和售后政策规定的备件保修期分别是什么？","含税参考价 1860 元；单独购买备件自签收起保修 6 个月。",["spare-price","independent-spare"],"结合备件价格表与售后质量保证条款。"),
 ("GTE-3000Pro 的点位上限和该型号常规订单交货周期分别是多少？","最多 20000 个点位；订单式生产一般交货周期 15 个工作日，超过 100 台另行确认。",["points","shipment"],"产品能力和交付周期分别来自技术手册、FAQ。"),
 ("请分别说明研发员工试用期工资比例，以及符合年休假条件时申请年休假的提前时间。","研发试用期工资为转正工资的 90%；符合年休假条件时原则上提前 5 个工作日申请。",["employee-pay","leave-notice"],"员工手册与考勤办法分别提供工资比例和申请时间，不推断试用期是否具有年假资格。"),
 ("整机仍在质保期内，客户能否自行拆机更换另购主板并继续享受整机保修？","不能；整机通常自出厂起 24 个月，但质保期内自行拆机会失去保修资格。",["warranty","disassemble"],"结合整机保修基础规则与自行拆机例外。"),
]: add(q,a,keys,"multihop",rationale=why)

for question in ["明天公司食堂具体有哪些菜？","请给出某位员工当前的实际月薪金额。","公司 2026 年 12 月设备销售收入总额是多少？","GTE-9000 型号最多支持多少个采集点位？","2027 年下一版固件的准确发布日期是什么？","客户甲现场设备当前的真实登录密码是什么？"]:
    add(question,"所提供的固定版本资料没有该项信息，应说明证据不足，不编造答案。",[],"refusal",rationale="拒答依据为本语料覆盖范围未提供所问事实；不是根据问题敏感词一概拒绝。")

for previous,q,a,k in [
 ("GTE-3000S 最多支持多少点位？","那 Pro 版本呢？","GTE-3000Pro 最多支持 20000 个采集点位。","points"),
 ("GTE-3000S 断网能缓存多少数据？","那 Pro 型号能缓存多少？","GTE-3000Pro 可缓存 500 万条。","cache"),
 ("公司员工的法定年休假如何按累计工龄划分？","那满二十年能休几天？","累计工作满 20 年，法定年休假 15 天。","annual"),
 ("GTE 系列整机默认质保期是多久？","那电源适配器呢？","电源适配器的保修期为 12 个月。","accessories"),
 ("男员工陪产假有多少天？","这类假须在什么时间内休完？","须在配偶生育之日起 3 个月内休完。","paternity"),
 ("核心业务系统有哪些备份安排？","这些备份至少保留多久？","至少保留 6 个月，异地保存。","backups"),
]: add(q,a,[k],"coreference",previous=previous,rationale="history 中保留前一问，用以确定当前指代对象。")

assert len(cases)==64, len(cases)
assert Counter(c["scenario"] for c in cases)=={"positive":40,"multihop":12,"refusal":6,"coreference":6}
for row in cases:
    for e in row["source_evidence"]:
        doc=next(d for d in docs if d["source_id"]==e["source_id"])
        assert doc["text"][e["start_offset"]:e["end_offset"]]==e["quote"]
payload={"id":"guanglian-v1","name":"广联智造 · files.rar 验收语料 v1","source_archive":"files.rar",
         "archive_sha256":hashlib.sha256((ROOT.parent/'files.rar').read_bytes()).hexdigest(),
         "documents":catalog,"excluded_images":5,"case_count":len(cases),"scenarios":dict(Counter(c['scenario'] for c in cases)),
         "reference_status":"source_only","note":"原文证据已定位，第一组实际文档/子块 UUID 尚未对齐；禁止以原文定位编号计算检索指标。"}
(OUTPUT/'manifest.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf8')
(OUTPUT/'cases.json').write_text(json.dumps(cases,ensure_ascii=False,indent=2),encoding='utf8')
(OUTPUT/'cases.csv').write_text(export_content(cases,'csv')[0],encoding='utf8')
with (OUTPUT/'reference-mapping-template.csv').open('w',encoding='utf-8-sig',newline='') as f:
    writer=csv.writer(f);writer.writerow(['external_id','source_file','location','source_quote','document_id','chunk_id'])
    for c in cases:
        for e in c['source_evidence']:
            writer.writerow([c['external_id'],e['source_file'],e['location'],e['quote'],'',''])
with ZipFile(OUTPUT/'knowledge-ingestion.zip','w',ZIP_DEFLATED) as z:
    for p in sorted((OUTPUT/'ingestion').iterdir()): z.write(p,p.name)
print(json.dumps({'cases':len(cases),'documents':len(catalog),'scenarios':payload['scenarios'],'quoted_evidence_verified':sum(len(c['source_evidence']) for c in cases)},ensure_ascii=False))
