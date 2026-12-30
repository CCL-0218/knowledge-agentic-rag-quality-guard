import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from time import monotonic

from sqlalchemy import select

from .adapter import query
from .db import Evaluation, Result, Session, now
from .metrics import aggregate, retrieval_metrics
from . import gate, judge, notifications

log = logging.getLogger(__name__)
executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="evaluation")


def schedule(task_id):
    executor.submit(run, task_id)


def run(task_id):
    try:
        asyncio.run(execute(task_id))
    except Exception:
        log.exception("Evaluation %s stopped", task_id)
        with Session.begin() as db:
            task = db.get(Evaluation, task_id)
            if task:
                task.status = "failed"
                task.completed_at = now()
                task.gate = gate.evaluate(task.snapshot or {}, task.summary or {}, task.status)
        try:
            notifications.notify_evaluation_finished(task_id)
        except Exception:
            log.exception("Could not create evaluation notification %s", task_id)


async def execute(task_id):
    with Session.begin() as db:
        task = db.get(Evaluation, task_id)
        task.status = "running"
        snap = task.snapshot
    config = snap["connection"]
    sem = asyncio.Semaphore(config["concurrency"])
    rate_lock = asyncio.Lock()
    next_start = 0.0

    async def one(case):
        nonlocal next_start
        async with sem:
            async with rate_lock:
                await asyncio.sleep(max(0, next_start - monotonic()))
                next_start = monotonic() + 1 / config["requests_per_second"]
            body = {"kb_id": snap["dataset"]["kb_id"], "question": case["question"],
                    "top_k": snap["parameters"]["top_k"], "rerank_enabled": snap["parameters"]["rerank_enabled"],
                    "previous_question": case["previous_question"]}
            try:
                if snap.get("retry", {}).get("kind") == "judge":
                    import copy
                    record = copy.deepcopy(snap["retry_records"][str(case["id"])] )
                    for key in ("case", "metrics", "judge", "result_id"):
                        record.pop(key, None)
                else:
                    history = case.get("history", [])
                    if len(history) > 1 or any(m["role"] != "user" for m in history):
                        raise ValueError("upstream_history_unsupported：v0.3 仅支持一条前一问；完整历史已保存，未静默截断")
                    record = await asyncio.wait_for(query(config, body), timeout=config["timeout_seconds"])
            except Exception as exc:
                # Credentials and raw exception repr are never persisted.
                error = "问答大脑请求超时" if isinstance(exc, TimeoutError) else str(exc) if isinstance(exc, ValueError) else "执行异常，请查看服务端日志"
                record = {"request": body, "response": {"status": "timeout" if isinstance(exc, TimeoutError) else "error", "answer": "", "attempts": [], "citations": [], "latency_ms": None},
                          "error": error, "source": config["mode"], "cited_chunk_ids": []}
            record.update({"case": case, "metrics": retrieval_metrics(case, record["response"], body["top_k"])})
            if snap.get("release", 1) >= 2:
                grade = await judge.score(snap.get("judge", {}), case, record["response"])
                record["judge"] = grade
                record["metrics"].update({"judge_status": grade["status"], **{m: grade[m]["score"] if grade.get(m) else None for m in ("faithfulness", "relevancy")}})
            with Session.begin() as db:
                db.add(Result(evaluation_id=task_id, case_id=case["id"], payload=record))
                task = db.get(Evaluation, task_id)
                task.progress += 1

    await asyncio.gather(*(one(c) for c in snap["cases"]))
    with Session.begin() as db:
        rows = db.scalars(select(Result).where(Result.evaluation_id == task_id).order_by(Result.case_id)).all()
        task = db.get(Evaluation, task_id)
        task.summary = aggregate([r.payload for r in rows])
        task.status = "completed_with_errors" if task.summary["fault_count"] or task.summary.get("judge_unknown_count") else "completed"
        task.completed_at = now()
        # Persist terminal status and its gate verdict atomically; readers never
        # observe a completed task with a missing or later-recomputed decision.
        task.gate = gate.evaluate(task.snapshot or {}, task.summary, task.status)
    try:
        notifications.notify_evaluation_finished(task_id)
    except Exception:
        log.exception("Could not create evaluation notification %s", task_id)
