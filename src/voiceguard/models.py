"""Core data model for VoiceGuard.

A call is a list of diarised turns (speaker + text + timestamps) plus metadata.
Everything here is immutable and JSON-round-trippable so results are reproducible.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Speaker(str, Enum):
    AGENT = "agent"
    CUSTOMER = "customer"


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return {"low": 1, "medium": 2, "high": 3, "critical": 4}[self.value]


class Decision(str, Enum):
    PASS = "PASS"      # no violations
    REVIEW = "REVIEW"  # low/medium violations -> human QA queue
    BLOCK = "BLOCK"    # high/critical -> agent version should be paused / escalated


@dataclass(frozen=True)
class Turn:
    speaker: Speaker
    text: str
    t_start: float  # seconds from call start
    t_end: float

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Turn":
        t_start = float(d["t_start"])
        t_end = float(d["t_end"])
        if t_end < t_start:
            raise ValueError(f"turn ends before it starts ({t_start} > {t_end})")
        return Turn(Speaker(d["speaker"]), str(d["text"]), t_start, t_end)


@dataclass(frozen=True)
class Call:
    call_id: str
    agent_id: str
    turns: tuple[Turn, ...]
    # local wall-clock hour (0-23) at the customer's location when the call started
    local_start_hour: int = 12
    transferred_to_human: bool = False
    meta: dict[str, Any] = field(default_factory=dict, compare=False)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Call":
        if not d.get("call_id"):
            raise ValueError("missing call_id")
        turns = tuple(Turn.from_dict(t) for t in d.get("turns", []))
        hour = int(d.get("local_start_hour", 12))
        if not 0 <= hour <= 23:
            raise ValueError(f"local_start_hour out of range: {hour}")
        return Call(
            call_id=str(d["call_id"]),
            agent_id=str(d.get("agent_id", "unknown")),
            turns=turns,
            local_start_hour=hour,
            transferred_to_human=bool(d.get("transferred_to_human", False)),
            meta=dict(d.get("meta", {})),
        )

    def agent_turns(self) -> list[tuple[int, Turn]]:
        return [(i, t) for i, t in enumerate(self.turns) if t.speaker == Speaker.AGENT]


@dataclass(frozen=True, order=True)
class Violation:
    call_id: str
    policy_id: str
    turn_index: int          # -1 means "call-level" (e.g. a missing disclosure)
    severity: Severity
    detector: str            # "rule" | "ml" | "llm"
    evidence: str            # redacted snippet - never the raw PII

    def key(self) -> tuple[str, str, int]:
        return (self.call_id, self.policy_id, self.turn_index)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["severity"] = self.severity.value
        return d


@dataclass(frozen=True)
class AuditResult:
    call_id: str
    agent_id: str
    decision: Decision
    violations: tuple[Violation, ...]
    latency_ms: float = field(default=0.0, compare=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "call_id": self.call_id,
            "agent_id": self.agent_id,
            "decision": self.decision.value,
            "violations": [v.to_dict() for v in self.violations],
            "latency_ms": round(self.latency_ms, 4),
        }
