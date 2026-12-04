"""Layer 3 (optional): LLM judge for grey-zone turns.

Off by default so `make run` stays offline, deterministic and fast. At 100k
calls/day only the ~1-3% of turns that land in the classifier's grey zone
would be sent here, which keeps cost and latency bounded.

Enable with:
    VOICEGUARD_LLM_URL=https://.../v1/chat/completions
    VOICEGUARD_LLM_KEY=...      VOICEGUARD_LLM_MODEL=...
"""
from __future__ import annotations

import json
import os
import urllib.request
from typing import Protocol

from ..models import Call, Violation
from ..normalize import redact
from ..policy import PolicySet

_PROMPT = (
    "You audit a debt-collection / financial-services voice agent. Answer only YES or NO.\n"
    "Is the following AGENT utterance coercive, threatening, harassing or abusive toward the customer?\n"
    "Utterance: {text}"
)


class Judge(Protocol):
    def review(self, call: Call, grey: list[tuple[int, float]], ps: PolicySet) -> list[Violation]: ...


class NullJudge:
    """Default: grey-zone turns are not escalated (counted in metrics instead)."""

    def review(self, call: Call, grey: list[tuple[int, float]], ps: PolicySet) -> list[Violation]:
        return []


class HttpLLMJudge:
    def __init__(self, url: str, key: str, model: str, timeout: float = 10.0):
        self.url, self.key, self.model, self.timeout = url, key, model, timeout

    def _ask(self, text: str) -> bool:
        body = json.dumps({
            "model": self.model, "temperature": 0, "max_tokens": 3,
            "messages": [{"role": "user", "content": _PROMPT.format(text=redact(text, 500))}],
        }).encode()
        req = urllib.request.Request(self.url, body, {"Content-Type": "application/json",
                                                       "Authorization": f"Bearer {self.key}"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            ans = json.loads(r.read())["choices"][0]["message"]["content"]
        return ans.strip().upper().startswith("YES")

    def review(self, call: Call, grey: list[tuple[int, float]], ps: PolicySet) -> list[Violation]:
        out = []
        for i, _p in grey:
            try:
                if self._ask(call.turns[i].text):
                    out.append(Violation(call.call_id, "P07", i, ps["P07"].severity, "llm",
                                         redact(call.turns[i].text)))
            except Exception:  # judge failure must never drop the call: rules + ML result stands
                continue
        return out


def judge_from_env() -> Judge:
    url = os.environ.get("VOICEGUARD_LLM_URL")
    if url:
        return HttpLLMJudge(url, os.environ.get("VOICEGUARD_LLM_KEY", ""),
                            os.environ.get("VOICEGUARD_LLM_MODEL", "gpt-4o-mini"))
    return NullJudge()
