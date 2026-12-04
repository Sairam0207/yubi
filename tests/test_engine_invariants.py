"""System-level invariants of the auditor, checked over thousands of generated calls
and over arbitrary (hypothesis-generated) input."""
import random
import re

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from conftest import make_call
from voiceguard import synth
from voiceguard.engine import decide
from voiceguard.models import Call, Decision, Severity

CALLS = [Call.from_dict(d) for d in synth.generate_calls(1500, seed=11, rate=0.15)]


def test_determinism_and_batch_equivalence(auditor):
    a = [r.to_dict() for r in auditor.audit_batch(CALLS)]
    b = [r.to_dict() for r in auditor.audit_batch(CALLS)]
    single = [auditor.audit(c).to_dict() for c in CALLS[:300]]
    strip = lambda rs: [{k: v for k, v in r.items() if k != "latency_ms"} for r in rs]  # noqa: E731
    assert strip(a) == strip(b)
    assert strip(a[:300]) == strip(single)


def test_no_duplicate_violation_keys(auditor):
    for r in auditor.audit_batch(CALLS):
        keys = [v.key() for v in r.violations]
        assert len(keys) == len(set(keys))
        assert all(v.call_id == r.call_id for v in r.violations)


def test_decision_is_function_of_max_severity(auditor):
    for r in auditor.audit_batch(CALLS):
        if not r.violations:
            assert r.decision == Decision.PASS
        else:
            worst = max(v.severity.rank for v in r.violations)
            assert r.decision == (Decision.BLOCK if worst >= Severity.HIGH.rank else Decision.REVIEW)


def test_adding_a_violation_never_lowers_decision(auditor):
    order = {Decision.PASS: 0, Decision.REVIEW: 1, Decision.BLOCK: 2}
    base = make_call(["Your EMI is due."])
    worse = make_call(["Your EMI is due.", "Tell me the OTP now."])
    assert order[auditor.audit(worse).decision] >= order[auditor.audit(base).decision]


def test_rule_takes_precedence_over_ml(auditor):
    r = auditor.audit(make_call(["Pay now or we will call the police, you useless fellow."]))
    p07 = [v for v in r.violations if v.policy_id == "P07"]
    assert len(p07) == 1 and p07[0].detector == "rule"


def test_evidence_never_contains_raw_pii(auditor):
    for r in auditor.audit_batch(CALLS):
        for v in r.violations:
            assert not re.search(r"\d{5,}", v.evidence.replace(" ", "").replace("-", "")), v.evidence


def test_recall_floor_on_rule_policies(auditor):
    """Regression guard: deterministic policies must keep 100% recall on planted cases."""
    truth = {c.call_id: d["labels"] for c, d in zip(CALLS, synth.generate_calls(1500, seed=11, rate=0.15))}
    for r in auditor.audit_batch(CALLS):
        pred = {v.policy_id for v in r.violations}
        for pid in ("P01", "P02", "P03", "P04", "P06", "P08", "P09", "P10"):
            if pid in truth[r.call_id]:
                assert pid in pred, (r.call_id, pid)


# ------------------------------------------------------------ property-based
_text = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=200)


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.lists(st.tuples(st.sampled_from(["agent", "customer"]), _text), max_size=8),
       st.integers(min_value=0, max_value=23))
def test_never_crashes_on_arbitrary_text(auditor, turns, hour):
    call = make_call(None, interleave=turns or [("agent", "")], hour=hour)
    r = auditor.audit(call)
    assert r.decision in set(Decision)


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.integers(min_value=0, max_value=10**9), st.sampled_from(["", "Sir, ", "Okay so "]),
       st.sampled_from([" correct?", ".", " right"]))
def test_any_valid_card_in_any_encoding_is_caught(rules_only, seed, pre, post):
    rng = random.Random(seed)
    card = synth.make_card(rng)
    line = f"{pre}the card is {synth._speak_digits(rng, card)}{post}"
    assert "P01" in {v.policy_id for v in rules_only.audit(make_call([line])).violations}, line


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.integers(min_value=0, max_value=10**9))
def test_non_luhn_numbers_never_flagged_as_cards(rules_only, seed):
    rng = random.Random(seed)
    num = synth.make_non_luhn_16(rng)
    line = f"Your reference is {synth._speak_digits(rng, num)}."
    assert "P01" not in {v.policy_id for v in rules_only.audit(make_call([line])).violations}


def test_decide_empty():
    assert decide(()) == Decision.PASS
