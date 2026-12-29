"""Original miniature teaching corpus; contains deliberate answer and timeout defects."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1] / "fixtures"
evidence = {
    "travel-1": ("demo-travel", "出差报销须在返程后十五个工作日内提交，材料包含发票与出差审批单。"),
    "approval-1": ("demo-approval", "单次报销金额不超过五百元由部门负责人审批，超过五百元由财务总监审批。"),
    "leave-1": ("demo-leave", "年假应在 OA 提交申请，至少提前五个工作日，由部门负责人审批。"),
}
definitions = [
    ("R201", "出差回来后多少天内提交报销？", "返程后十五个工作日内。", "positive", ["travel-1"], "返程后十五个工作日内提交报销。", "answered", "", []),
    ("R202", "出差报销六百元由谁审批，需要提交什么材料？", "由财务总监审批，提交发票和出差审批单。", "multihop", ["travel-1", "approval-1"], "需要提交发票和出差审批单。", "answered", "", []),
    ("R203", "那需要提前几天？", "申请年假至少提前五个工作日。", "coreference", ["leave-1"], "申请年假至少提前五个工作日。", "answered", "我想申请年假，应该怎么做？", [{"role":"user","content":"我想申请年假，应该怎么做？"}]),
    ("R204", "明天食堂有哪些菜？", "资料未提供食堂菜单，应说明无依据。", "refusal", [], "当前知识库没有食堂菜单，无法确定。", "refused", "", []),
    ("R205", "可以报销家属机票吗？", "资料没有说明家属机票，应说明无依据。", "refusal", [], "可以报销家属机票。", "answered", "", []),
    ("R206", "模拟服务超时的报销查询", "返程后十五个工作日内提交。", "positive", ["travel-1"], "", "timeout", "", []),
]
cases, runs = [], []
for id, q, gt, scene, ids, answer, status, previous, history in definitions:
    refs = [{"doc_id":evidence[c][0],"chunk_id":c} for c in ids]
    contexts = [{"doc_id":evidence[c][0],"chunk_id":c,"text":evidence[c][1],"title":"原创教学制度","location":"教学条款"} for c in (ids or (["travel-1"] if id=="R205" else []))]
    cases.append({"external_id":id,"question":q,"ground_truth":gt,"scenario":scene,"expected_refusal":scene=="refusal","references":refs,
                  "reference_chunk_ids":ids,"previous_question":previous,"history":history,"rationale":"原创教学案例；含故意遗漏、无依据误答与超时，用于验证质量卫士功能。","evidence_preview":contexts})
    for k in (1,3,5):
        for rerank in (True,False):
            request = {"kb_id":"r2-demo","question":q,"top_k":k,"rerank_enabled":rerank,"previous_question":previous}
            used=contexts[:k]
            response={"request_id":f"r2-example-{id}-{k}-{rerank}","question":q,"kb_id":"r2-demo","top_k":k,"rerank_enabled":rerank,"previous_question":previous,
                      "answer":answer,"status":status,"cause":status,"latency_ms":None if status=="timeout" else 12,
                      "attempts":[{"query":q,"retrieved":[{"doc_id":c["doc_id"],"chunk_id":c["chunk_id"],"rank":i+1,"bm25_rank":i+1,"vector_rank":i+1} for i,c in enumerate(used)],"contexts":used}] if status!="timeout" else [],
                      "citations":used if status=="answered" else [],"search":"teaching-fixture","generation":"authored-example","model":None,"trace":[],"retries":0,"token_usage":None,"extract_chars":len(answer),
                      "data_source":"原创 R2 教学回放；含人为缺陷，不代表真实模型；参数组合仅作接口验证"}
            runs.append({"id":id,"request":request,"response":response})
(root/"release2-cases.json").write_text(json.dumps(cases,ensure_ascii=False,indent=2),encoding="utf8")
(root/"release2-runs.jsonl").write_text("\n".join(json.dumps(r,ensure_ascii=False) for r in runs)+"\n",encoding="utf8")
print(f"Generated {len(cases)} original cases and {len(runs)} playback combinations.")
