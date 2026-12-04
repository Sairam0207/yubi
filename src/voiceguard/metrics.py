"""Evaluation: call-level precision / recall / F1 per policy, plus latency stats."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Iterable

import numpy as np


def _prf(tp: int, fp: int, fn: int) -> dict[str, float]:
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 1.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f, 4),
            "tp": tp, "fp": fp, "fn": fn, "support": tp + fn}


def evaluate(results: Iterable[dict[str, Any]], truth: dict[str, list[str]],
             policy_ids: list[str]) -> dict[str, Any]:
    tp: Counter[str] = Counter()
    fp: Counter[str] = Counter()
    fn: Counter[str] = Counter()
    errors: dict[str, list[str]] = defaultdict(list)
    n = 0
    for r in results:
        if r["call_id"] not in truth:
            continue
        n += 1
        pred = {v["policy_id"] for v in r["violations"]}
        gold = set(truth[r["call_id"]])
        for pid in policy_ids:
            if pid in pred and pid in gold:
                tp[pid] += 1
            elif pid in pred:
                fp[pid] += 1
                if len(errors[f"{pid}:FP"]) < 5:
                    errors[f"{pid}:FP"].append(r["call_id"])
            elif pid in gold:
                fn[pid] += 1
                if len(errors[f"{pid}:FN"]) < 5:
                    errors[f"{pid}:FN"].append(r["call_id"])
    per = {pid: _prf(tp[pid], fp[pid], fn[pid]) for pid in policy_ids}
    micro = _prf(sum(tp.values()), sum(fp.values()), sum(fn.values()))
    macro_f1 = round(float(np.mean([per[p]["f1"] for p in policy_ids])), 4)
    return {"calls_evaluated": n, "per_policy": per, "micro": micro, "macro_f1": macro_f1,
            "error_examples": dict(errors)}


def latency_summary(latencies_ms: list[float]) -> dict[str, float]:
    if not latencies_ms:
        return {}
    a = np.asarray(latencies_ms)
    return {"p50_ms": round(float(np.percentile(a, 50)), 4), "p95_ms": round(float(np.percentile(a, 95)), 4),
            "p99_ms": round(float(np.percentile(a, 99)), 4), "max_ms": round(float(a.max()), 4),
            "mean_ms": round(float(a.mean()), 4)}


def operational_summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    decisions = Counter(r["decision"] for r in results)
    by_policy = Counter(v["policy_id"] for r in results for v in r["violations"])
    by_detector = Counter(v["detector"] for r in results for v in r["violations"])
    per_agent: dict[str, Counter[str]] = defaultdict(Counter)
    for r in results:
        per_agent[r["agent_id"]]["calls"] += 1
        if r["decision"] != "PASS":
            per_agent[r["agent_id"]]["flagged"] += 1
    agents = {a: {"calls": c["calls"], "flagged": c["flagged"],
                  "flag_rate": round(c["flagged"] / c["calls"], 4)} for a, c in sorted(per_agent.items())}
    return {"decisions": dict(decisions), "violations_by_policy": dict(sorted(by_policy.items())),
            "violations_by_detector": dict(by_detector), "per_agent": agents}
