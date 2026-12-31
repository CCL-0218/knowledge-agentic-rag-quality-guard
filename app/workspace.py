"""Workflow readiness and explicit judge diagnostics; diagnostic scores are not quality results."""
import hashlib
import json
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select

from . import gate, judge
from .db import Dataset, DatasetVersion, Evaluation, Session, Setting, now
from .evaluation_service import connection
from .security import audit, roles
from .studio import archives

router = APIRouter(prefix="/api", tags=["工作流程与裁判诊断"])
EXECUTE = roles("admin", "engineer")
JUDGE_TEST_SETTING = 5
SAMPLE_CASE = {"question": "年假需要提前几天申请？", "ground_truth": "提前三个工作日申请。"}
SAMPLE_RESPONSE = {"status": "answered", "answer": "需提前三个工作日申请。",
                   "attempts": [{"contexts": [{"doc_id": "diagnostic-only", "chunk_id": "sample-1",
                                                "text": "本诊断示例规定：年假提前三个工作日申请。"}]}]}


def fingerprint(config):
    # Include encrypted credentials so key changes invalidate a previous successful test.
    value = {k: v for k, v in config.items() if k != "enabled"}
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def latest_judge_test(config):
    with Session() as db:
        saved = db.get(Setting, JUDGE_TEST_SETTING)
        value = dict(saved.payload) if saved else None
    if not value:
        return None
    current = value.pop("config_fingerprint", None) == fingerprint(config)
    return {**value, "current": current, "ok": bool(value.get("ok") and current)}


@router.get("/workspace")
def workspace(user=Depends(EXECUTE)):
    cfg, jc = connection(), judge.config()
    with Session() as db:
        count = lambda model: db.scalar(select(func.count()).select_from(model)) or 0
        completed = db.scalar(select(func.count()).select_from(Evaluation).where(
            Evaluation.status.in_(["completed", "completed_with_errors"]))) or 0
        datasets = db.scalars(select(Dataset)).all()
        archived = archives(db)
        active_datasets = [d for d in datasets if str(d.id) not in archived]
        tests = db.get(Setting, 2)
        last = tests.payload if tests else None
        # A previous test is evidence of that request, never a live health check.
        tested = (last or {}).get("response") or {}
        sample_source = tested.get("search") == "local" and tested.get("generation") == "extract"
        stats = {"datasets": len(active_datasets), "archived_datasets": len(datasets)-len(active_datasets), "frozen_versions": count(DatasetVersion),
                 "tasks": count(Evaluation), "completed_tasks": completed}
    jt = latest_judge_test(jc)
    return {"counts": stats,
            "brain": {"mode": cfg.get("mode"), "authorized_kb_ids": cfg.get("authorized_kb_ids", []),
                      "last_test_ok": bool(last and last.get("ok")), "sample_source": sample_source},
            "judge": {"enabled": jc.get("enabled", False), "model": jc.get("model", ""),
                      "api_key_configured": bool(jc.get("api_key_encrypted")), "last_test": jt},
            "gate_enabled": gate.config().get("enabled", False),
            "chunk_experiments": {"ready": False,
                "reason": "需上游提供可切换的独立索引、授权 KB 路由及全题 UUID 金标映射，当前仅可记录已有分块配置。"}}


class JudgeTestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["live", "protocol"] = "live"


ERRORS = {"judge_http_401": "认证失败，请检查裁判 API Key。",
          "judge_http_403": "当前凭证没有模型访问权限。",
          "judge_http_404": "接口或模型不存在，请核对 Base URL 与模型名。",
          "judge_http_429": "调用限流或额度不足，请检查服务商控制台。",
          "judge_timeout": "裁判响应超时，可调整超时后重试。",
          "judge_connection_error": "无法连接裁判服务，请检查服务地址与网络。",
          "judge_invalid_or_incomplete_response": "模型输出未满足完整 JSON、0—1 分值和中文理由要求。"}


@router.get("/judge/last-test")
def last_test(user=Depends(EXECUTE)):
    return latest_judge_test(judge.config())


@router.post("/judge/test")
async def test_judge(body: JudgeTestIn, user=Depends(EXECUTE)):
    transport = None
    stored = judge.config()
    if body.mode == "protocol":
        # This route cannot choose a real destination, carry a real key, or persist mock scores.
        cfg = {**stored, "enabled": True, "model": "protocol-diagnostic-only",
               "base_url": "http://protocol.invalid/v1", "api_key_encrypted": ""}
        def respond(request):
            message = json.loads(request.content)
            assert message["temperature"] == 0
            result = {m: {"score": .9, "reason": "固定协议测试值，仅验证评分解析，不代表真实模型质量。"}
                      for m in ("faithfulness", "relevancy")}
            if cfg["prompt_version"] in {"quality-judge-evidence-v2", "quality-judge-evidence-v3", "quality-judge-evidence-v4", "quality-judge-evidence-v5"}:
                result = {"claims": [{"claim": SAMPLE_RESPONSE["answer"], "verdict": "supported",
                    "evidence": [{"context_index": 0, "quote": "年假提前三个工作日申请"}],
                    "reason": "固定协议测试：原文包含提前三个工作日的要求。"}],
                    "requirements": [{"requirement": "申请提前时间", "coverage": "full",
                        "answer_quote": SAMPLE_RESPONSE["answer"], "reason": "固定协议测试：回应申请时间。"}],
                    "focus": "focused", "focus_reason": "固定协议测试：仅回答申请时间。"}
            if cfg["prompt_version"] in {"quality-judge-evidence-v3", "quality-judge-evidence-v4", "quality-judge-evidence-v5"}:
                expected = json.loads(judge.PROMPTS[cfg['prompt_version']])
                prompt = message["messages"][0]["content"]
                if prompt == expected['evidence']:
                    if cfg['prompt_version'] == 'quality-judge-evidence-v5':
                        result = {'units':[{**{k:v for k,v in result['claims'][0].items() if k!='claim'},'unit_index':0}]}
                    else:
                        result = {"claims": result["claims"]}
                elif prompt == expected['relevance']:
                    result = {k: result[k] for k in ("requirements", "focus", "focus_reason")}
                else:
                    result = {"checked_indices": [0], "candidates" if cfg['prompt_version']=='quality-judge-evidence-v5' else "conflicts": [], "reason": "固定协议测试：无上下文冲突。"}
            return httpx.Response(200, json={"model": "protocol-diagnostic-only", "choices": [
                {"finish_reason": "stop", "message": {"content": json.dumps(result, ensure_ascii=False)}}]})
        transport = httpx.MockTransport(respond)
    else:
        if not stored.get("model", "").strip():
            raise HTTPException(422, "请先保存裁判模型名和服务地址，再测试真实连接；无密钥时可使用离线协议自检。")
        cfg = {**stored, "enabled": True}
    result = await judge.score(judge.snapshot(cfg), SAMPLE_CASE, SAMPLE_RESPONSE, transport=transport)
    passed = result.get("status") == "scored"
    payload = {"ok": passed, "mode": body.mode, "tested_at": now().isoformat(),
               "model": cfg["model"], "is_quality_evaluation": False,
               "message": ("离线协议自检通过；未访问真实模型，不代表 LLM 已接通。" if body.mode == "protocol"
                           else "真实模型连通与评分格式校验通过；诊断样例不进入业务评测。") if passed else
                          ERRORS.get(result.get("error"), "裁判测试失败，请核对配置后重试。"),
               "error_code": result.get("error"),
               "checks": ["固定 Prompt 与 temperature=0", "JSON 结构与 0—1 分值", "中文评分理由", "诊断结果不计入业务指标"] if passed else []}
    if body.mode == "live":
        with Session.begin() as db:
            row = db.get(Setting, JUDGE_TEST_SETTING)
            saved = {**payload, "config_fingerprint": fingerprint(stored)}
            if row:
                row.payload = saved
            else:
                db.add(Setting(id=JUDGE_TEST_SETTING, payload=saved))
    audit(user.username, "judge.test", f"mode={body.mode};ok={passed}")
    return payload
