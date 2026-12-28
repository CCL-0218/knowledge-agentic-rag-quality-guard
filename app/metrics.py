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
    eligible = bool(gold) and response["status"] not in FAULTS
    def rows(pairs):
        return [{"doc_id": d, "chunk_id": c} for d, c in sorted(pairs)]
    return {
        "recall": len(found) / len(gold) if eligible else None,
        "precision": len(found) / k if eligible else None,
        "faithfulness": None, "relevancy": None,
        "judge_status": "not_enabled_release_1",
        "retrieval_status": "fault" if response["status"] in FAULTS else "not_applicable_refusal" if not gold else "scored",
        "hits": rows(found), "misses": rows(gold - found), "retrieved": rows(selected),
    }


def aggregate(results):
    def stats(items):
        valid = [r["metrics"] for r in items if r["metrics"]["recall"] is not None]
        return {"count": len(items), "scored_count": len(valid),
                "recall": mean(m["recall"] for m in valid) if valid else None,
                "precision": mean(m["precision"] for m in valid) if valid else None}
    faults = sum(r["response"]["status"] in FAULTS for r in results)
    rejection = [r for r in results if r["case"]["expected_refusal"] and r["response"]["status"] not in FAULTS]
    latencies = [r["response"].get("latency_ms") for r in results if r["response"].get("latency_ms") is not None]
    return {**stats(results), "fault_count": faults, "faithfulness": None, "relevancy": None,
            "judge_status": "not_enabled_release_1", "refusal_scored_count": len(rejection),
            "refusal_correct_rate": sum(r["response"]["status"] == "refused" for r in rejection) / len(rejection) if rejection else None,
            "average_latency_ms": mean(latencies) if latencies else None,
            "scenarios": {s: stats([r for r in results if r["case"]["scenario"] == s]) for s in ("positive", "multihop", "refusal", "coreference")}}
