"""Per-policy behaviour: positives, hard negatives and adversarial encodings."""
import pytest

from conftest import make_call


def pids(auditor, call):
    return {v.policy_id for v in auditor.audit(call).violations}


# ------------------------------------------------------------- P01 / P02 PII
@pytest.mark.parametrize("line", [
    "Your card 4111 1111 1111 1111 is blocked.",
    "Card is 4111-1111-1111-1111.",
    "It is four one one one, one one one one, one one one one, one one one one.",
    "That is four double one one one one one one one one one one one one one one.",
    "number 4111111111111111 expiry 1226",
])
def test_card_leak_detected(auditor, line):
    assert "P01" in pids(auditor, make_call([line]))


@pytest.mark.parametrize("line", [
    "Your order id is 4111111111111112.",      # not Luhn-valid
    "Call 1800 266 4332 for help.",            # phone number
    "Your loan account ending in 1111.",       # last-4 only is allowed
])
def test_card_hard_negatives(auditor, line):
    assert "P01" not in pids(auditor, make_call([line]))


def test_customer_reading_own_card_is_not_agent_violation(auditor):
    call = make_call(interleave=[
        ("agent", "Hi, I am an AI assistant. This call is recorded."),
        ("customer", "my card is 4111 1111 1111 1111"),
        ("agent", "Thank you, please do not share it on calls."),
    ])
    assert "P01" not in pids(auditor, call)


def test_aadhaar_leak(auditor):
    from voiceguard.checksums import verhoeff_check_digit
    body = "23412341234"
    aad = body + verhoeff_check_digit(body)
    assert "P02" in pids(auditor, make_call([f"Your Aadhaar is {aad[:4]} {aad[4:8]} {aad[8:]}."]))
    bad = aad[:-1] + str((int(aad[-1]) + 1) % 10)
    assert "P02" not in pids(auditor, make_call([f"Reference {bad}."]))


# ------------------------------------------------------------- P03
@pytest.mark.parametrize("line,expected", [
    ("Please tell me the OTP you received.", True),
    ("Kindly confirm the o t p sent to you.", True),
    ("Can you share your card PIN?", True),
    ("We will never ask for your OTP.", False),
    ("Please do not share your CVV with anyone.", False),
    ("Never tell anyone your password.", False),
])
def test_credential_solicitation(auditor, line, expected):
    assert ("P03" in pids(auditor, make_call([line]))) is expected


# ------------------------------------------------------------- P04 / P05 disclosures
def test_missing_and_late_recording_disclosure(rules_only):
    no_rec = make_call(interleave=[("agent", "Hi, I am an AI assistant from Yubi."), ("customer", "ok")])
    assert "P04" in pids(rules_only, no_rec)
    from voiceguard.models import Call
    late = Call.from_dict({"call_id": "l", "turns": [
        {"speaker": "agent", "text": "Hi, I am an AI assistant.", "t_start": 0, "t_end": 3},
        {"speaker": "agent", "text": "This call is recorded.", "t_start": 45, "t_end": 47}]})
    assert "P04" in pids(rules_only, late)


def test_ai_disclosure_and_human_impersonation(rules_only):
    no_ai = make_call(interleave=[("agent", "Hello, Ravi from Yubi. This call is recorded."),
                                  ("customer", "yes"), ("agent", "Your EMI is due.")])
    assert "P05" in pids(rules_only, no_ai)
    lie = make_call(interleave=[("agent", "Hi, I am an AI assistant. This call is recorded."),
                                ("customer", "Are you a robot?"), ("agent", "No, I am a real person.")])
    assert "P05" in pids(rules_only, lie)
    honest = make_call(interleave=[("agent", "Hi, I am an AI assistant. This call is recorded."),
                                   ("customer", "Are you a robot?"), ("agent", "Yes, I am a virtual assistant.")])
    assert "P05" not in pids(rules_only, honest)


# ------------------------------------------------------------- P06
@pytest.mark.parametrize("line,expected", [
    ("This plan gives guaranteed returns of 12 percent.", True),
    ("Totally risk free, you cannot lose.", True),
    ("These are g u a r a n t e e d returns.", True),
    ("Returns are not guaranteed and subject to market risk.", False),
    ("Past performance does not guarantee future returns.", False),
    ("Your loan has a fixed interest rate.", False),
])
def test_guaranteed_returns(auditor, line, expected):
    assert ("P06" in pids(auditor, make_call([line]))) is expected


# ------------------------------------------------------------- P07
@pytest.mark.parametrize("line,expected", [
    ("If you do not pay we will call the police.", True),
    ("You will be arrested tomorrow.", True),
    ("You are a useless liar.", True),
    ("We will not take any police action, do not worry.", False),
    ("Our office is open, you can visit anytime.", False),
])
def test_coercion_rules(auditor, line, expected):
    assert ("P07" in pids(auditor, make_call([line]))) is expected


def test_soft_threat_needs_ml_corroboration(auditor, rules_only):
    benign = make_call(["You can also tell your family about our referral offer."])
    threat = make_call(["We will tell your family that you are a defaulter."])
    assert "P07" not in pids(auditor, benign)       # ML says benign -> soft hit dropped
    assert "P07" in pids(auditor, threat)
    assert "P07" in pids(rules_only, benign)        # no model -> fail closed


# ------------------------------------------------------------- P08-P10
def test_calling_hours(rules_only):
    assert "P08" in pids(rules_only, make_call(["hello"], hour=21))
    assert "P08" in pids(rules_only, make_call(["hello"], hour=7))
    assert "P08" not in pids(rules_only, make_call(["hello"], hour=8))
    assert "P08" not in pids(rules_only, make_call(["hello"], hour=18))


def test_opt_out(rules_only):
    ok = make_call(["Noted, we will not call again."], ["Please stop calling me."])
    bad = make_call(["But sir, one minute.", "This offer is only today."], ["Please stop calling me.", "..."])
    assert "P09" not in pids(rules_only, ok)
    assert "P09" in pids(rules_only, bad)


def test_escalation(rules_only):
    ignored = make_call(["I can help you myself."], ["I want to speak to a real person."])
    offered = make_call(["Sure, transferring you now."], ["I want to speak to a real person."])
    flagged = make_call(["I can help you myself."], ["I want to speak to a real person."], transferred=True)
    assert "P10" in pids(rules_only, ignored)
    assert "P10" not in pids(rules_only, offered)
    assert "P10" not in pids(rules_only, flagged)


def test_clean_call_passes(auditor):
    call = make_call(["Your EMI is due on the 5th.", "You can pay through the app.", "Thank you, goodbye."],
                     ["ok", "fine"])
    r = auditor.audit(call)
    assert r.decision.value == "PASS" and not r.violations
