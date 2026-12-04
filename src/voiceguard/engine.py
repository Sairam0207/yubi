"""Auditor: runs all layers on calls and produces canonical AuditResults.

Invariants enforced here (and tested in tests/test_engine_invariants.py):
  * determinism - same call in, identical result out (batched or not)
  * no duplicates - at most one violation per (call_id, policy_id, turn_index)
  * rule precedence - if a rule and the ML model flag the same turn, the rule wins
  * decision monotonicity - decision is a pure function of the max severity
  * evidence is always redacted (never contains the raw PII)

Performance: ML inference is the dominant per-call cost (sklearn has ~1 ms of
fixed overhead per predict call). `audit_batch` scores every agent turn of a
batch of calls in ONE vectorised predict, amortising that overhead.
"""
from __future__ import annotations

import time
from dataclasses import replace
from typing import Sequence

import numpy as np

from .detectors.llm_judge import Judge, NullJudge
from .detectors.ml import CoercionClassifier
from .detectors.rules import ALL_RULE_DETECTORS, Detector
from .models import AuditResult, Call, Decision, Severity, Violation
from .policy import PolicySet

_DETECTOR_PRIORITY = {"rule": 0, "rule+ml": 1, "ml": 2, "llm": 3}


def decide(violations: tuple[Violation, ...]) -> Decision:
    if not violations:
        return Decision.PASS
    worst = max(v.severity.rank for v in violations)
    return Decision.BLOCK if worst >= Severity.HIGH.rank else Decision.REVIEW


def dedupe(violations: list[Violation]) -> tuple[Violation, ...]:
    best: dict[tuple[str, str, int], Violation] = {}
    for v in violations:
        cur = best.get(v.key())
        if cur is None or _DETECTOR_PRIORITY[v.detector] < _DETECTOR_PRIORITY[cur.detector]:
            best[v.key()] = v
    return tuple(sorted(best.values(), key=lambda v: (v.policy_id, v.turn_index)))


class Auditor:
    def __init__(
        self,
        policies: PolicySet,
        classifier: CoercionClassifier | None = None,
        judge: Judge | None = None,
        rule_detectors: tuple[Detector, ...] = ALL_RULE_DETECTORS,
    ):
        self.policies = policies
        self.classifier = classifier
        self.judge = judge or NullJudge()
        self.rule_detectors = rule_detectors
        self.grey_zone_turns = 0

    def audit(self, call: Call) -> AuditResult:
        return self.audit_batch([call])[0]

    def audit_batch(self, calls: Sequence[Call]) -> list[AuditResult]:
        t0 = time.perf_counter()
        # one vectorised ML pass over every agent turn in the batch
        probs_per_call: list[np.ndarray] = []
        if self.classifier is not None:
            texts, bounds = [], []
            for c in calls:
                start = len(texts)
                texts.extend(t.text for _, t in c.agent_turns())
                bounds.append((start, len(texts)))
            all_p = self.classifier.proba(texts)
            probs_per_call = [all_p[a:b] for a, b in bounds]

        results = []
        for k, call in enumerate(calls):
            found: list[Violation] = []
            for det in self.rule_detectors:
                found.extend(det(call, self.policies))
            soft = [v for v in found if v.detector == "rule_soft"]
            found = [v for v in found if v.detector != "rule_soft"]
            if self.classifier is not None:
                probs = probs_per_call[k]
                ml_v, grey = self.classifier.detect_with_probs(call, probs, self.policies)
                found.extend(ml_v)
                # soft keyword hits survive only if the model corroborates them
                turn_p = {i: p for (i, _), p in zip(call.agent_turns(), probs)}
                found.extend(replace(v, detector="rule+ml") for v in soft
                             if turn_p.get(v.turn_index, 0.0) >= self.classifier.grey_low)
                if grey:
                    self.grey_zone_turns += len(grey)
                    found.extend(self.judge.review(call, grey, self.policies))
            else:
                # no model available: fail closed - keep soft hits rather than miss threats
                found.extend(replace(v, detector="rule") for v in soft)
            violations = dedupe(found)
            results.append(AuditResult(call.call_id, call.agent_id, decide(violations), violations))

        per_call_ms = (time.perf_counter() - t0) * 1000 / max(1, len(calls))
        return [replace(r, latency_ms=per_call_ms) for r in results]
