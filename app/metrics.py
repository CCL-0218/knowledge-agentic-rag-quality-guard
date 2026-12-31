from statistics import mean

FAULTS = {"timeout", "budget", "unavailable", "interrupted", "error"}


def retrieval_metrics(case, response, k):
    """v0.3: first attempt, ordered by rank, pair identity, unique candidates."""
    gold = {(r["doc_id"], r["chunk_id"]) for r in case["references"]}
    attempts = response.get("attempts", [])
    selected = []
    for item in sorted((attempts[0].get("retrieved", []) if attempts else []), key=lambda x: x["rank"]):
        pair = (item["doc_id"], item["chunk_id"])
        if pair not in selected:
            selected.append(pair)
        if len(selected) == k:
            break
    found = gold.intersection(selected)
    pending = case.get("reference_status") == "source_only"
    eligible = bool(gold) and response["status"] not in FAULTS and not pending
    def rows(pairs):
        return [{"doc_id": d, "chunk_id": c} for d, c in sorted(pairs)]
    return {
        "recall": len(found) / len(gold) if eligible else None,
        "precision": len(found) / k if eligible else None,
        "faithfulness": None, "relevancy": None,
        "judge_status": "not_enabled_release_1",
        "retrieval_status": "pending_reference_mapping" if pending else "fault" if response["status"] in FAULTS else "not_applicable_refusal" if not gold else "scored",
        "hits": rows(found), "misses": rows(gold - found), "retrieved": rows(selected),
    }


def aggregate(results):
    def stats(items):
        valid = [r["metrics"] for r in items if r["metrics"]["recall"] is not None]
        judged = [r["metrics"] for r in items if r["metrics"].get("judge_status") == "scored"]
        return {"count": len(items), "scored_count": len(valid), "judge_scored_count": len(judged),
                "recall": mean(m["recall"] for m in valid) if valid else None,
                "precision": mean(m["precision"] for m in valid) if valid else None,
                "faithfulness": mean(m["faithfulness"] for m in judged) if judged else None,
                "relevancy": mean(m["relevancy"] for m in judged) if judged else None}
    faults = sum(r["response"]["status"] in FAULTS for r in results)
    rejection = [r for r in results if r["case"]["expected_refusal"] and r["response"]["status"] not in FAULTS]
    latencies = [r["response"].get("latency_ms") for r in results if r["response"].get("latency_ms") is not None]
    normal = [r for r in results if not r["case"]["expected_refusal"] and r["response"]["status"] not in FAULTS]
    judge_errors = sum(r["metrics"].get("judge_status") == "unknown" for r in results)
    return {**stats(results), "fault_count": faults,
            'zero_faithfulness_count': sum(r['metrics'].get('judge_status') == 'scored' and r['metrics'].get('faithfulness') == 0 for r in results),
            'judge_coverage': sum(r['metrics'].get('judge_status') == 'scored' for r in normal) / len(normal) if normal else None,
            "judge_status": "partial_or_unknown" if judge_errors else "scored" if any(r["metrics"].get("judge_status") == "scored" for r in results) else "not_scored",
            "judge_unknown_count": judge_errors, "refusal_scored_count": len(rejection),
            "refusal_total_count": sum(r["case"]["expected_refusal"] for r in results),
            "refusal_fault_count": sum(r["case"]["expected_refusal"] and r["response"]["status"] in FAULTS for r in results),
            "refusal_correct_rate": sum(r["response"]["status"] == "refused" for r in rejection) / len(rejection) if rejection else None,
            "refusal_false_answer_rate": sum(r["response"]["status"] == "answered" for r in rejection) / len(rejection) if rejection else None,
            "over_refusal_rate": sum(r["response"]["status"] == "refused" for r in normal) / len(normal) if normal else None,
            "average_latency_ms": mean(latencies) if latencies else None,
            "scenarios": {s: stats([r for r in results if r["case"]["scenario"] == s]) for s in ("positive", "multihop", "refusal", "coreference")}}


def bad_reasons(result, threshold=.8):
    case, response, metrics = result["case"], result["response"], result["metrics"]
    reasons = []
    if response["status"] in FAULTS:
        reasons.append("execution_fault")
    elif case["expected_refusal"] and response["status"] != "refused":
        reasons.append("false_answer")
    elif not case["expected_refusal"] and response["status"] == "refused":
        reasons.append("over_refusal")
    if metrics.get("recall") is not None and metrics["recall"] < threshold:
        reasons.append("missed_retrieval")
    if metrics.get("precision") is not None and metrics["precision"] < threshold:
        reasons.append("low_precision")
    if metrics.get("faithfulness") is not None and metrics["faithfulness"] < threshold:
        reasons.append("hallucination")
    if metrics.get("relevancy") is not None and metrics["relevancy"] < threshold:
        reasons.append("low_relevancy")
    if metrics.get("judge_status") == "unknown":
        reasons.append("judge_unknown")
    return reasons
