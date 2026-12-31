import io
import json
import zipfile

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Inches, Pt


def experiment_docx(report):
    """Export comparison and the saved human conclusion without private task snapshots."""
    document = Document()
    normal = document.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "SimSun")
    document.add_heading("质量卫士 · 参数调优对比与结论", 0)
    document.add_paragraph(f"实验 #{report['id']}：{report['name']}；状态：{report['status']}。")
    document.add_paragraph(f"对照变量：{report['variable']}；冻结版本摘要：{report['fairness']['dataset_version']}。")
    document.add_paragraph("同一冻结题集、服务与裁判快照，每次只改变一个变量。未知值不计零分。")
    if report['baseline'].get('source') == 'fixture':
        document.add_paragraph("本实验使用离线教学回放，只验证流程，不代表真实参数收益。")
    document.add_heading("基线与变体", 1)
    metrics = ('recall', 'precision', 'faithfulness', 'relevancy')
    fmt = lambda value: '未评分' if value is None else f'{value:.2%}'
    table = document.add_table(rows=1, cols=8)
    table.style = 'Table Grid'
    for cell, title in zip(table.rows[0].cells, ('组别 / 任务', '参数值', *metrics, '检索/裁判有效数', '故障/未知数')):
        cell.text = title
    for point in [report['baseline'], *report['variants']]:
        cells = table.add_row().cells
        values = (f"{point.get('label')} / #{point['task_id']}", str(point['value']),
                  *(fmt(point.get('metrics', {}).get(m)) for m in metrics),
                  f"{point.get('scored_count', 0)}/{point.get('judge_scored_count', 0)}",
                  f"{point.get('fault_count', 0)}/{point.get('judge_unknown_count', 0)}")
        for cell, value in zip(cells, values):
            cell.text = value
    document.add_heading('相对基线差值', 1)
    for delta in report['deltas']:
        document.add_paragraph(delta['label'] + '：' + '；'.join(
            f"{m}：" + ('未评分' if delta['metrics'][m] is None else f"{delta['metrics'][m] * 100:+.2f} 个百分点") for m in metrics))
    document.add_heading('人工调优结论', 1)
    conclusion = report.get('conclusion') or {}
    for title, key in [('推荐配置', 'recommendation'), ('结论', 'conclusion'), ('适用限制', 'limitations'), ('保存人', 'saved_by'), ('保存时间', 'saved_at')]:
        document.add_paragraph(f"{title}：{conclusion.get(key) or '尚未填写'}")
    document.add_paragraph('推荐为人工保存的实验结论，需结合有效样本、故障、服务来源复核；不会自动改动问答系统参数。')
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def docx_report(report):
    d = Document()
    section = d.sections[0]
    section.top_margin = section.bottom_margin = section.left_margin = section.right_margin = Inches(0.8)
    for name in ("Normal", "Title", "Heading 1", "Heading 2"):
        style = d.styles[name]
        style.font.name = "Times New Roman"
        style.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "SimSun")
        style.font.color.rgb = __import__("docx").shared.RGBColor(0, 0, 0)
    d.styles["Normal"].font.size = Pt(11)
    d.styles["Normal"].paragraph_format.space_after = Pt(5)
    d.styles["Title"].font.size = Pt(18)
    for border in d.styles["Title"].element.xpath("./w:pPr/w:pBdr/w:bottom"):
        border.set(qn("w:val"), "nil")
    d.add_heading("质量卫士 · 质量评估报告", 0)
    d.add_paragraph(f"任务 #{report['id']}    状态：{report['status']}    创建时间：{report['created_at']} UTC")
    snap, summary = report["snapshot"], report["summary"]
    d.add_paragraph("缺失、未配置或失败的裁判评分为未知，不计零分。裁判分数为模型判断，需结合证据复核。")
    gate = report.get("gate") or {}
    gate_label = {"pass": "通过（pass）", "fail": "未通过（fail）", "inconclusive": "无法判定（inconclusive）", "disabled": "未启用（disabled）"}.get(gate.get("status"), "旧版未评估（disabled）")
    d.add_heading("质量门禁结论", 1)
    d.add_paragraph(f"门禁状态：{gate_label}；判定时间：{gate.get('evaluated_at') or '无'}；配置版本：{gate.get('config_version') if gate.get('config_version') is not None else '旧版无快照'}。")
    thresholds = gate.get("thresholds") or {}
    metrics = gate.get("metrics") or {}
    denominators = gate.get("denominators") or {}
    def fmt(v):
        return "不适用 / 未启用" if v is None else f"{v:.4f}"
    gtable = d.add_table(rows=1, cols=5)
    gtable.style = "Table Grid"
    for c, text in zip(gtable.rows[0].cells, ("指标", "实测值", "阈值", "有效分母", "判定")):
        c.text = text
    for m, title in (("recall", "Recall"), ("precision", "Precision"), ("faithfulness", "Faithfulness"), ("relevancy", "Relevancy")):
        cells = gtable.add_row().cells
        value, thr = metrics.get(m), thresholds.get(m)
        cells[0].text = title
        cells[1].text = fmt(value)
        observing = m in gate.get('observation_metrics', [])
        cells[2].text = '仅观察' if observing else fmt(thr)
        cells[3].text = str(denominators.get(m, 0))
        cells[4].text = '不参与准入' if observing else ("未知" if value is None else ("低于阈值" if thr is not None and value < thr else "达标"))
    d.add_paragraph(f"最低有效样本数：{gate.get('minimum_scored_samples') if gate.get('minimum_scored_samples') is not None else '无快照'}。判定说明：{'；'.join(gate.get('reasons') or [])}。")
    if gate.get("legacy"):
        d.add_paragraph("该任务为旧 R2 任务，创建时无门禁配置快照，因此显示未启用 / 旧版未评估，不补判历史结论。")
    if snap.get("retry"):
        d.add_paragraph(f"本报告仅包含失败重试子集；原任务 #{snap['retry']['parent_task_id']}，不可与全量任务直接比较均分。")
    if snap.get("frozen_version"):
        d.add_paragraph(f"冻结版本：{snap['frozen_version'].get('label')}（#{snap['frozen_version'].get('id')}）；输入快照：{snap['dataset_version']}")
    if snap.get("judge", {}).get("enabled"):
        j = snap["judge"]
        d.add_paragraph(f"裁判：{j.get('model')}；服务版本说明：{j.get('provider_revision')}；提示词：{j.get('prompt_version')}；temperature=0。固定参数不保证供应商返回严格确定。")
    if report.get('human_review'):
        human = report['human_review']
        d.add_heading('人工评分复核（独立于机器门禁）', 1)
        d.add_paragraph(f"状态：{human['status']}。{human['scope']}。")
        for reason in human['blockers']:
            d.add_paragraph('待处理：' + reason)
        for item in human['items']:
            assisted = item.get('ai_review')
            if assisted:
                d.add_paragraph(f"AI审核（不计人工放行）· 结果 #{item['result_id']}：{assisted['decision']}；记录账号：{assisted['reviewer']}；时间：{assisted['reviewed_at']}；忠实度：{assisted['faithfulness']}；相关性：{assisted['relevancy']}；依据：{assisted['reason']}")
            review = item.get('review')
            if review:
                d.add_paragraph(f"结果 #{item['result_id']}：{review['decision']}；复核人：{review['reviewer']}；时间：{review['reviewed_at']}；人工忠实度：{review['faithfulness']}；人工相关性：{review['relevancy']}；依据：{review['reason']}")
    if snap["connection"]["mode"] == "fixture":
        d.add_paragraph("数据来源：第二组离线教学回放（local / extract），仅用于开发验证，不代表线上模型质量。")
    d.add_heading("数据与参数快照", 1)
    for key, value in {"数据集": snap["dataset"]["name"], "数据集快照": snap["dataset_version"], "语料版本": snap["dataset"]["corpus_revision"], "样例数": len(snap["cases"]), **snap["parameters"]}.items():
        d.add_paragraph(f"{key}：{value}")
    d.add_heading("指标口径与结果", 1)
    d.add_paragraph("首轮 attempts[0].retrieved 按 rank 排序，以 (doc_id, chunk_id) 去重后取前 K 条。Recall 分母为金标数，Precision 分母固定为 K。拒答题与故障不进入正向检索均值。补查、最终引用与检索指标分开记录。")
    table = d.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    for c, text in zip(table.rows[0].cells, ("分组", "Recall@k", "Precision@k", "Faithfulness", "Relevancy")):
        c.text = text
    for name, values in [("总体", summary), *summary.get("scenarios", {}).items()]:
        cells = table.add_row().cells
        cells[0].text, cells[1].text, cells[2].text = name, fmt(values.get("recall")), fmt(values.get("precision"))
        cells[3].text, cells[4].text = fmt(values.get("faithfulness")), fmt(values.get("relevancy"))
    d.add_paragraph(f"裁判有效样例：{summary.get('judge_scored_count', 0)}；未知评分：{summary.get('judge_unknown_count', 0)}；有效拒答题：{summary.get('refusal_scored_count', 0)}；拒答正确率：{fmt(summary.get('refusal_correct_rate'))}；误答率：{fmt(summary.get('refusal_false_answer_rate'))}。")
    d.add_paragraph(f"有效检索评分样例：{summary.get('scored_count', 0)}；故障：{summary.get('fault_count', 0)}；完成结果：{report['progress']}/{len(snap['cases'])}。")
    d.add_heading("坏例与改进方向", 1)
    from .metrics import bad_reasons
    bad = [r for r in report["results"] if bad_reasons(r)]
    d.add_paragraph(f"共 {len(bad)} 条需复核（分析筛选阈值 0.8，不是上线门禁）。召回缺失应核对金标、改写与召回；证据充分但回答失真时检查生成。低 Precision 不直接证明错排，需人工确认。")
    for item in bad:
        d.add_paragraph(f"{item['case'].get('external_id') or item['case']['id']}：{item['case']['question']}；状态 {item['response']['status']}；Recall {fmt(item['metrics']['recall'])}")
    d.add_heading("逐条结果", 1)
    for item in report["results"]:
        case, response, metrics = item["case"], item["response"], item["metrics"]
        d.add_heading(f"{case.get('external_id') or case['id']} · {case['question']}", 2)
        for label, value in [("场景", case["scenario"]), ("标准答案", case["ground_truth"]), ("实际回答", response["answer"] or "无"),
                             ("状态", response["status"]), ("Recall@k", fmt(metrics["recall"])), ("Precision@k", fmt(metrics["precision"])),
                             ("命中证据", json.dumps(metrics["hits"], ensure_ascii=False)), ("缺失证据", json.dumps(metrics["misses"], ensure_ascii=False))]:
            d.add_paragraph(f"{label}：{value}")
        if item.get("error"):
            d.add_paragraph("错误：" + item["error"])
        for metric in ("faithfulness", "relevancy"):
            grade = item.get("judge", {}).get(metric)
            d.add_paragraph(f"{metric}：{fmt(metrics.get(metric))}；理由：{grade.get('reason') if grade else '未评分 / 不适用'}")
        assessment = item.get("judge", {}).get("assessment")
        if assessment:
            d.add_paragraph("评分规则：" + item["judge"].get("rubric_version", "") + "；模型证据分类需人工复核，尚非人工校准后的准确率证明。")
            for claim in assessment["claims"]:
                d.add_paragraph(f"事实核验：{claim['claim']}；分类：{claim['verdict']}；说明：{claim['reason']}")
                for evidence in claim["evidence"]:
                    d.add_paragraph(f"上下文 #{evidence['context_index'] + 1} 原文：{evidence['quote']}")
            for requirement in assessment["requirements"]:
                d.add_paragraph(f"需求覆盖：{requirement['requirement']}；{requirement['coverage']}；回答引文：{requirement['answer_quote'] or '无'}；{requirement['reason']}")
        if case.get("history"):
            d.add_paragraph("对话上下文：" + json.dumps(case["history"], ensure_ascii=False))
        if case.get("rationale"):
            d.add_paragraph("标注依据：" + case["rationale"])
        for evidence in case.get("source_evidence", []):
            d.add_paragraph(f"标准原文：{evidence['source_file']}，{evidence['source_version']}，{evidence['location']}。")
            d.add_paragraph(evidence["quote"])
    d.core_properties.created = __import__("datetime").datetime(2000, 1, 1)
    d.core_properties.modified = __import__("datetime").datetime(2000, 1, 1)
    buf = io.BytesIO()
    d.save(buf)
    # Fixed zip timestamps make repeated exports byte-for-byte stable.
    output = io.BytesIO()
    with zipfile.ZipFile(buf) as src, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in sorted(src.namelist()):
            entry = zipfile.ZipInfo(name, date_time=(2000, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            dst.writestr(entry, src.read(name))
    return output.getvalue()
