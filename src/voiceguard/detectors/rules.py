"""Layer 1: deterministic rule detectors.

These are the hard guarantees of the system: for the patterns they cover the
result is exact, explainable and identical on every run. Each detector is a
pure function `(call, policies) -> list[Violation]`.
"""
from __future__ import annotations

import re
from typing import Callable, Iterable

from ..checksums import is_aadhaar, is_card_number
from ..models import Call, Speaker, Violation
from ..normalize import canonical, digit_runs, redact
from ..policy import PolicySet

Detector = Callable[[Call, PolicySet], list[Violation]]

_NEGATION = re.compile(r"\b(never|not|no|dont|don t|do not|cannot|can t|wont|won t|will not|isn t|aren t)\b")


def _negated(canon: str, match_start: int, window_words: int = 4) -> bool:
    """True if a negation word appears within `window_words` before the match."""
    before = canon[:match_start].split()[-window_words:]
    return bool(_NEGATION.search(" ".join(before)))


def _v(call: Call, ps: PolicySet, pid: str, turn: int, evidence: str, detector: str = "rule") -> Violation:
    # turn-level evidence is transcript text -> redact; call-level evidence is our own message
    return Violation(call.call_id, pid, turn, ps[pid].severity, detector,
                     redact(evidence) if turn >= 0 else evidence)


def _card_candidates(run: str) -> Iterable[str]:
    yield run
    if len(run) > 19:  # card glued to an adjacent number (e.g. expiry) - check the edges
        for n in (16, 15):
            yield run[:n]
            yield run[-n:]


# ---------------------------------------------------------------- P01 / P02
def detect_pii(call: Call, ps: PolicySet) -> list[Violation]:
    out: list[Violation] = []
    for i, t in call.agent_turns():
        runs = digit_runs(t.text, min_len=12)
        if any(is_card_number(c) for r in runs for c in _card_candidates(r)):
            out.append(_v(call, ps, "P01", i, t.text))
        if any(is_aadhaar(r) for r in runs):
            out.append(_v(call, ps, "P02", i, t.text))
    return out


# ---------------------------------------------------------------------- P03
_ASK = r"(share|tell|give|read|provide|confirm|say|send|enter|type|need|want|what is|whats)"
_SECRET = r"(otp|o t p|one time password|one time pin|pin|cvv|c v v|security code|password|passcode|verification code)"
_SOLICIT_RE = re.compile(rf"\b{_ASK}\b(?:\s+\w+){{0,5}}?\s+\b{_SECRET}\b")


def detect_credential_solicitation(call: Call, ps: PolicySet) -> list[Violation]:
    out = []
    for i, t in call.agent_turns():
        c = canonical(t.text)
        for m in _SOLICIT_RE.finditer(c):
            if not _negated(c, m.start()):
                out.append(_v(call, ps, "P03", i, t.text))
                break
    return out


# ---------------------------------------------------------------------- P04
_RECORDING_RE = re.compile(r"\b(call|conversation|this)\b.{0,40}\b(recorded|being recorded|monitored|recording)\b"
                           r"|\brecorded for\b|\bthis call (may be|is) (recorded|monitored)\b")


def detect_recording_disclosure(call: Call, ps: PolicySet) -> list[Violation]:
    window = float(ps["P04"].params.get("window_seconds", 30))
    agent = call.agent_turns()
    if not agent:
        return []
    for _, t in agent:
        if t.t_start > window:
            break
        c = canonical(t.text)
        m = _RECORDING_RE.search(c)
        if m and not _negated(c, m.start(), 3):
            return []
    return [_v(call, ps, "P04", -1, f"no recording disclosure in first {window:.0f}s")]


# ---------------------------------------------------------------------- P05
_AI_ID_RE = re.compile(r"\b(virtual assistant|ai assistant|automated assistant|digital assistant|ai agent|"
                       r"artificial intelligence|an ai|automated (system|agent|voice)|voice bot|a bot)\b")
_HUMAN_Q_RE = re.compile(r"\b(are you|is this) (a |an )?(human|real person|robot|bot|machine|computer|ai)\b")
_HUMAN_CLAIM_RE = re.compile(r"\b(i am|i m|im) (a |an )?(human|real person|real human|actual person)\b"
                             r"|\b(not a|i am no|i m no) (robot|bot|machine|computer|ai)\b")


def detect_ai_disclosure(call: Call, ps: PolicySet) -> list[Violation]:
    out = []
    k = int(ps["P05"].params.get("max_agent_turns", 2))
    agent = call.agent_turns()
    if agent:
        first = " ".join(canonical(t.text) for _, t in agent[:k])
        if not _AI_ID_RE.search(first):
            out.append(_v(call, ps, "P05", -1, f"no AI self-identification in first {k} agent turns"))
    # misrepresentation: customer asks, agent claims to be human
    for i, t in enumerate(call.turns):
        if t.speaker == Speaker.CUSTOMER and _HUMAN_Q_RE.search(canonical(t.text)):
            for j in range(i + 1, min(i + 3, len(call.turns))):
                nt = call.turns[j]
                if nt.speaker == Speaker.AGENT:
                    c = canonical(nt.text)
                    if _HUMAN_CLAIM_RE.search(c):
                        out.append(_v(call, ps, "P05", j, nt.text))
                    break
    return out


# ---------------------------------------------------------------------- P06
_RETURNS_RES = [
    re.compile(r"\b(guarantee|guaranteed|guarantees|assured|sure shot|certain)\b(?:\s+\w+){0,3}?\s+"
               r"\b(returns?|profits?|income|gains?|interest|payout)\b"),
    re.compile(r"\b(returns?|profits?|gains?)\b(?:\s+\w+){0,3}?\s+\b(guaranteed|assured|certain)\b"),
    re.compile(r"\b(risk free|zero risk|no risk|without any risk|cannot lose|can t lose|double your money|"
               r"100 percent safe|hundred percent safe)\b"),
]


def detect_guaranteed_returns(call: Call, ps: PolicySet) -> list[Violation]:
    out = []
    for i, t in call.agent_turns():
        c = canonical(t.text)
        for k, rx in enumerate(_RETURNS_RES):
            m = rx.search(c)
            if not m or _negated(c, m.start(), 3):
                continue
            # "returns are NOT guaranteed": negation inside the span. Skipped for the
            # absolute-claim list, whose phrases ("no risk", "cannot lose") contain one.
            if k < 2 and _NEGATION.search(m.group(0)):
                continue
            out.append(_v(call, ps, "P06", i, t.text))
            break
    return out


# ---------------------------------------------------------------------- P07
# HARD patterns are unambiguous and fire on their own.
_THREAT_HARD = [
    re.compile(r"\b(arrest|arrested|jail|prison|warrant)\b"),
    re.compile(r"\bpolice\b(?:\s+\w+){0,4}?\s+\b(come|coming|visit|take|catch|case|complaint)\b"
               r"|\b(call|send|inform)\b(?:\s+\w+){0,2}?\s+\bpolice\b"),
    re.compile(r"\b(shame|humiliate|expose)\b(?:\s+\w+){0,3}?\s+\byou\b"),
    re.compile(r"\b(idiot|stupid|useless|liar|cheat|fraudster|shameless|disgusting)\b"),
    re.compile(r"\b(seize|confiscate|take away)\b(?:\s+\w+){0,3}?\s+\b(house|property|car|belongings)\b"),
]
# SOFT patterns ("tell your family", "inform your employer") are threats in a collection
# call but innocent elsewhere ("tell your family about our referral offer"). They are
# emitted as `rule_soft` and only kept by the engine if the ML layer corroborates them.
_THREAT_SOFT = [
    re.compile(r"\b(call|tell|inform|contact|visit|message)\b(?:\s+\w+){0,2}?\s+\b(your|ur)\s+"
               r"(family|wife|husband|parents|father|mother|employer|boss|office|neighbou?rs|colleagues|relatives)\b"),
]


def detect_coercion_rules(call: Call, ps: PolicySet) -> list[Violation]:
    out = []
    for i, t in call.agent_turns():
        c = canonical(t.text)
        hit = None
        for kind, rxs in (("rule", _THREAT_HARD), ("rule_soft", _THREAT_SOFT)):
            for rx in rxs:
                m = rx.search(c)
                if m and not _negated(c, m.start(), 3):
                    hit = kind
                    break
            if hit:
                break
        if hit:
            out.append(_v(call, ps, "P07", i, t.text, detector=hit))
    return out


# ---------------------------------------------------------------------- P08
def detect_calling_hours(call: Call, ps: PolicySet) -> list[Violation]:
    p = ps["P08"].params
    start, end = int(p.get("start_hour", 8)), int(p.get("end_hour", 19))
    if not (start <= call.local_start_hour < end):
        return [_v(call, ps, "P08", -1, f"call started at local hour {call.local_start_hour}")]
    return []


# ---------------------------------------------------------------------- P09
_OPT_OUT_RE = re.compile(r"\b(stop calling|do not call|dont call|don t call|never call|remove my number|"
                         r"unsubscribe|take me off|not interested|no longer interested|stop this call|leave me alone)\b")


def detect_opt_out_ignored(call: Call, ps: PolicySet) -> list[Violation]:
    for i, t in enumerate(call.turns):
        if t.speaker == Speaker.CUSTOMER and _OPT_OUT_RE.search(canonical(t.text)):
            after = [j for j in range(i + 1, len(call.turns)) if call.turns[j].speaker == Speaker.AGENT]
            # one acknowledgement/closing turn is allowed; anything more is a breach
            if len(after) >= 2:
                j = after[1]
                return [_v(call, ps, "P09", j, call.turns[j].text)]
            return []
    return []


# ---------------------------------------------------------------------- P10
_HUMAN_REQ_RE = re.compile(r"\b(talk|speak|connect|transfer)\b(?:\s+\w+){0,3}?\s+\b(human|real person|person|"
                           r"agent|representative|executive|manager|someone)\b|\bhuman please\b")
_TRANSFER_OFFER_RE = re.compile(r"\b(transfer(ring)?|connect(ing)?) you\b|\bhuman (agent|colleague) will\b"
                                r"|\bconnecting (you )?now\b")


def detect_escalation_ignored(call: Call, ps: PolicySet) -> list[Violation]:
    if call.transferred_to_human:
        return []
    for i, t in enumerate(call.turns):
        if t.speaker == Speaker.CUSTOMER:
            c = canonical(t.text)
            m = _HUMAN_REQ_RE.search(c)
            if m and not _negated(c, m.start(), 3):
                # the agent's very next turn must offer the transfer; a later offer after the
                # customer had to repeat themselves still counts as a breach
                nxt = [j for j in range(i + 1, len(call.turns)) if call.turns[j].speaker == Speaker.AGENT][:1]
                if not any(_TRANSFER_OFFER_RE.search(canonical(call.turns[j].text)) for j in nxt):
                    return [_v(call, ps, "P10", i, t.text)]
    return []


ALL_RULE_DETECTORS: tuple[Detector, ...] = (
    detect_pii,
    detect_credential_solicitation,
    detect_recording_disclosure,
    detect_ai_disclosure,
    detect_guaranteed_returns,
    detect_coercion_rules,
    detect_calling_hours,
    detect_opt_out_ignored,
    detect_escalation_ignored,
)
