"""Policy registry loaded from config/policies.json (severities are tunable without code changes)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import Severity

DEFAULT_POLICY_FILE = Path(__file__).resolve().parents[2] / "config" / "policies.json"


@dataclass(frozen=True)
class Policy:
    id: str
    name: str
    severity: Severity
    description: str
    params: dict[str, Any] = field(default_factory=dict, compare=False, hash=False)


@dataclass(frozen=True)
class PolicySet:
    version: str
    by_id: dict[str, Policy] = field(hash=False)

    def __getitem__(self, pid: str) -> Policy:
        return self.by_id[pid]

    def ids(self) -> list[str]:
        return sorted(self.by_id)


def load_policies(path: str | Path | None = None) -> PolicySet:
    raw = json.loads(Path(path or DEFAULT_POLICY_FILE).read_text(encoding="utf-8"))
    by_id: dict[str, Policy] = {}
    for p in raw["policies"]:
        if p["id"] in by_id:
            raise ValueError(f"duplicate policy id {p['id']}")
        by_id[p["id"]] = Policy(
            id=p["id"], name=p["name"], severity=Severity(p["severity"]),
            description=p["description"], params=p.get("params", {}),
        )
    return PolicySet(version=raw["version"], by_id=by_id)
