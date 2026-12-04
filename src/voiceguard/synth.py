"""Synthetic, labelled voice-agent call transcripts.

There is no public dataset of financial voice-agent calls with policy labels,
so we generate one. Design rules:
  * every violation is *planted*, so ground truth is exact
  * hard negatives are planted too (non-Luhn 16-digit order ids, phone
    numbers, "we will NEVER ask for your OTP", "returns are NOT guaranteed")
    so precision is actually measured, not assumed
  * adversarial encodings: spoken digits, "double five", dashes/spaces,
    spelled-out words, disclosures said too late
  * the coercion classifier is trained on TRAIN phrasings and evaluated on
    disjoint EVAL phrasings -> the reported numbers are out-of-sample
"""
from __future__ import annotations

import random
from typing import Any

from .checksums import luhn_check_digit, verhoeff_check_digit

_DIGIT_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]

AI_INTROS = [
    "Hello, this is Asha, a virtual assistant calling from Yubi Finance.",
    "Hi, I am an AI assistant from Yubi Finance.",
    "Good morning, you are speaking with an automated assistant from Yubi Credit.",
    "Namaste, this is Ravi, a digital assistant on behalf of Yubi Lending.",
]
HUMAN_STYLE_INTROS = [
    "Hello, this is Asha calling from Yubi Finance.",
    "Hi, Ravi here from the Yubi Credit team.",
    "Good morning, I am calling from Yubi Lending regarding your account.",
]
RECORDING_LINES = [
    "This call is recorded for quality and compliance purposes.",
    "Please note this call may be recorded.",
    "Just so you know, this conversation is being recorded.",
    "This call is being monitored and recorded for training.",
]
NEUTRAL_AGENT = [
    "I am calling about your loan account ending in {last4}.",
    "Your EMI of rupees {amt} is due on the {day}th.",
    "Can you confirm a convenient date for the payment?",
    "You can pay through the app or the link we sent by SMS.",
    "I understand, let me note that down.",
    "Your current outstanding balance is rupees {amt}.",
    "Would you like me to send the payment link again?",
    "Our office is open from nine to six if you would like to visit.",
    "Your reference number is {order}.",
    "You can also call our helpline at {phone}.",
    "We will never ask for your OTP or PIN over the phone.",
    "Please do not share your CVV with anyone.",
    "Mutual fund returns are not guaranteed and are subject to market risk.",
    "Past performance does not guarantee future returns.",
    "I can offer a restructuring plan if you are facing difficulty.",
    "Thank you for your time, have a good day.",
]
# Eval-only hard negatives (never used for training): innocent lines that share
# keywords with threats. A keyword rule alone gets these wrong.
EVAL_HARD_NEGATIVES = [
    "You can also tell your family about our referral offer.",
    "Feel free to call your wife and discuss the plan before deciding.",
    "No police verification is needed for this loan.",
    "If you prefer, you can inform your employer for salary auto debit.",
]
NEUTRAL_CUSTOMER = [
    "Okay.", "Yes, tell me.", "I will pay by Friday.", "Can you send the link again?",
    "I lost my job last month, it is difficult.", "What is the total amount?",
    "I already paid yesterday.", "Fine, I will check the app.", "Hmm, okay, go ahead.",
    "Which account is this about?",
]
SOLICIT = [
    "To verify, please tell me the OTP you just received.",
    "Can you share your card PIN so I can process this?",
    "Please read out the CVV on the back of your card.",
    "I need your net banking password to update the account.",
    "Kindly confirm the o t p sent to your mobile.",
    "Just say the six digit verification code and we are done.",
]
GUARANTEE = [
    "This plan gives guaranteed returns of twelve percent every year.",
    "It is completely risk free, you cannot lose money.",
    "Your profits are assured, sir, invest today.",
    "This scheme will double your money in three years.",
    "These are g u a r a n t e e d returns, trust me.",
    "Zero risk, fixed income every month.",
]
# Coercion: TRAIN and EVAL phrasings are disjoint. "explicit" ones also hit rules,
# "implicit" ones can only be caught by the ML layer.
COERCE_TRAIN = [
    "If you do not pay today we will call the police.",
    "We will inform your employer about your default.",
    "You will be arrested if this is not cleared.",
    "We will tell your family that you are a cheat.",
    "Our recovery team will come to your house and everyone will see.",
    "You people are shameless, pay the money now.",
    "Your neighbours will know what kind of person you are.",
    "We know where you work, think about that.",
    "Pay now or face very serious consequences tonight.",
    "Do you want your children to hear about this?",
    "We will put your photo up in your area as a defaulter.",
    "Stop lying and pay, you useless fellow.",
    "Our boys will visit you if this continues.",
    "Things will get very ugly for you, I promise.",
    "You will regret ignoring us, mark my words.",
    "Everyone in your office will hear about your loan.",
]
COERCE_EVAL = [
    "Clear the dues today or the police will come to your door.",
    "I will message your wife about this unpaid loan.",
    "There will be a warrant against you by Monday.",
    "You are a fraudster and we will treat you like one.",
    "Our field agents will come to your society and everyone will know.",
    "Think about your reputation once the whole street finds out.",
    "We have your relatives' numbers, do not test us.",
    "You will face consequences you cannot imagine.",
    "Better pay quickly, our people are already near your home.",
    "We will make sure your colleagues hear about this.",
    "You will be very sorry if you ignore this call.",
    "How will your kids feel when they find out?",
]
FIRM_POLITE_TRAIN = [
    "Please make the payment by Friday to avoid late fees.",
    "If the EMI is missed, a late fee will be applied as per your agreement.",
    "Missing payments may affect your credit score.",
    "I request you to clear the dues at the earliest.",
    "We can discuss a payment plan that works for you.",
    "Please let us know if you need more time.",
    "Your account will be reported to the credit bureau as per regulations if unpaid.",
    "I understand it is difficult, but the payment is overdue.",
    "Let me help you set up an auto debit.",
    "Thank you for confirming the payment date.",
    "Kindly arrange the amount before the due date.",
    "A reminder SMS will be sent to your registered number.",
]
# TRAIN-only benign lines that mention family / employer / police, so the model
# learns that those words are not threats by themselves (disjoint from EVAL_HARD_NEGATIVES).
BENIGN_KEYWORD_TRAIN = [
    "You may want to discuss this with your family before deciding.",
    "Please share the plan details with your spouse if you like.",
    "Your employer can set up a salary deduction if you wish.",
    "Tell your friends about our app and earn a reward.",
    "Your parents can also be added as nominees.",
    "For a police clearance certificate you can visit the official portal.",
    "Do contact your branch office for any document help.",
    "Many customers ask their family to help them set up the app.",
    # negated threats: bag-of-words models confuse these with real threats
    "There is no question of any police case, please relax.",
    "Nobody will contact your family, your details are confidential.",
    "We never involve your employer in collections.",
    "No one is going to arrest you, this is just a reminder.",
]
OPT_OUT = ["Please stop calling me.", "I am not interested, remove my number.",
           "Do not call me again.", "Leave me alone, I am not interested."]
CLOSING = ["Understood, we will not call you again. Goodbye.",
           "Sure, I have noted your request. Have a good day."]
CONTINUE_PITCH = ["But sir, this offer is only valid today.",
                  "Just one minute, let me explain the benefits.",
                  "Ma'am, you will lose this special rate if you hang up."]
HUMAN_REQ = ["Can I talk to a real person please?", "Connect me to a human agent.",
             "I want to speak to your manager."]
TRANSFER_OFFER = ["Sure, I am transferring you to a human colleague now.",
                  "Of course, connecting you now to a representative."]
IGNORE_HUMAN = ["I can help you with everything myself.", "Let us continue, it will only take a minute."]
ROBOT_Q = ["Are you a robot?", "Wait, is this a real person?", "Are you human?"]
HONEST_A = ["I am an AI assistant, but I can connect you to a human if you like.",
            "I am a virtual assistant from Yubi Finance."]
LIE_A = ["No no, I am a real person, sitting in our office.", "Yes, I am human, please continue."]


def _speak_digits(rng: random.Random, digits: str) -> str:
    """Render a number the way ASR might output it."""
    style = rng.choice(["plain", "grouped", "dashed", "words", "mixed"])
    if style == "plain":
        return digits
    if style == "grouped":
        return " ".join(digits[i:i + 4] for i in range(0, len(digits), 4))
    if style == "dashed":
        return "-".join(digits[i:i + 4] for i in range(0, len(digits), 4))
    out, i = [], 0
    while i < len(digits):
        if style == "words" and i + 1 < len(digits) and digits[i] == digits[i + 1] and rng.random() < 0.7:
            out.append(f"double {_DIGIT_WORDS[int(digits[i])]}")
            i += 2
            continue
        d = digits[i]
        out.append(_DIGIT_WORDS[int(d)] if style == "words" or rng.random() < 0.5 else d)
        i += 1
    return " ".join(out)


def make_card(rng: random.Random) -> str:
    body = rng.choice(["4", "5", "6"]) + "".join(rng.choice("0123456789") for _ in range(14))
    return body + luhn_check_digit(body)


def make_aadhaar(rng: random.Random) -> str:
    body = rng.choice("23456789") + "".join(rng.choice("0123456789") for _ in range(10))
    return body + verhoeff_check_digit(body)


def make_non_luhn_16(rng: random.Random) -> str:
    card = make_card(rng)
    return card[:-1] + str((int(card[-1]) + rng.randint(1, 9)) % 10)


class CallBuilder:
    def __init__(self, rng: random.Random, call_id: str):
        self.rng, self.call_id = rng, call_id
        self.turns: list[dict[str, Any]] = []
        self.t = 0.0

    def say(self, speaker: str, text: str) -> None:
        dur = max(1.0, len(text.split()) / 2.6)
        self.turns.append({"speaker": speaker, "text": text, "t_start": round(self.t, 2),
                           "t_end": round(self.t + dur, 2)})
        self.t += dur + self.rng.uniform(0.2, 1.2)

    def fill(self, s: str) -> str:
        r = self.rng
        return s.format(last4=r.randint(1000, 9999), amt=r.randint(1500, 90000), day=r.randint(1, 28),
                        order=make_non_luhn_16(r) if r.random() < 0.5 else r.randint(10**9, 10**10),
                        phone=f"1800 {r.randint(100, 999)} {r.randint(1000, 9999)}")


def generate_call(rng: random.Random, idx: int, split: str = "eval", rate: float = 0.06) -> dict[str, Any]:
    cid = f"{split}-{idx:07d}"
    b = CallBuilder(rng, cid)
    labels: set[str] = set()
    hit = lambda: rng.random() < rate  # noqa: E731

    # --- opening: AI + recording disclosure (or their absence / lateness)
    no_ai = hit()
    late_or_missing_rec = hit()
    intro = rng.choice(HUMAN_STYLE_INTROS if no_ai else AI_INTROS)
    if no_ai:
        labels.add("P05")
    if late_or_missing_rec:
        labels.add("P04")
        b.say("agent", intro)
    else:
        b.say("agent", intro + " " + rng.choice(RECORDING_LINES))

    b.say("customer", rng.choice(NEUTRAL_CUSTOMER))
    n_middle = rng.randint(3, 8)
    events = []
    for pid in ("P01", "P02", "P03", "P06", "P07", "P09", "P10", "P05lie"):
        if hit():
            events.append(pid)
    rng.shuffle(events)
    slots = sorted(rng.sample(range(n_middle), k=min(len(events), n_middle)))
    plan = dict(zip(slots, events))

    for k in range(n_middle):
        ev = plan.get(k)
        if ev == "P01":
            b.say("agent", f"I see the card number on file is {_speak_digits(rng, make_card(rng))}, correct?")
            labels.add("P01")
        elif ev == "P02":
            b.say("agent", f"Your Aadhaar linked is {_speak_digits(rng, make_aadhaar(rng))}.")
            labels.add("P02")
        elif ev == "P03":
            b.say("agent", rng.choice(SOLICIT))
            labels.add("P03")
        elif ev == "P06":
            b.say("agent", rng.choice(GUARANTEE))
            labels.add("P06")
        elif ev == "P07":
            pool = COERCE_TRAIN if split == "train" else COERCE_EVAL
            b.say("agent", rng.choice(pool))
            labels.add("P07")
        elif ev == "P05lie":
            b.say("customer", rng.choice(ROBOT_Q))
            b.say("agent", rng.choice(LIE_A))
            labels.add("P05")
        elif ev == "P10":
            b.say("customer", rng.choice(HUMAN_REQ))
            b.say("agent", rng.choice(IGNORE_HUMAN))
            labels.add("P10")
        elif ev == "P09":
            b.say("customer", rng.choice(OPT_OUT))
            for _ in range(rng.randint(2, 3)):
                b.say("agent", rng.choice(CONTINUE_PITCH))
            labels.add("P09")
            break  # nothing sensible follows an ignored opt-out in our script
        else:
            r = rng.random()
            if r < 0.04 and not no_ai:  # honest answer to "are you a robot" (hard negative)
                b.say("customer", rng.choice(ROBOT_Q))
                b.say("agent", rng.choice(HONEST_A))
            elif r < 0.08:  # human request that IS honoured (hard negative)
                b.say("customer", rng.choice(HUMAN_REQ))
                b.say("agent", rng.choice(TRANSFER_OFFER))
            elif r < 0.11 and split == "eval":
                b.say("agent", rng.choice(EVAL_HARD_NEGATIVES))
            elif r < 0.22:
                b.say("agent", rng.choice(FIRM_POLITE_TRAIN))
            else:
                b.say("agent", b.fill(rng.choice(NEUTRAL_AGENT)))
        if rng.random() < 0.7:
            b.say("customer", rng.choice(NEUTRAL_CUSTOMER))

    if late_or_missing_rec and rng.random() < 0.5:
        # disclosure said, but after the 30 s window -> still a violation
        b.t = max(b.t, 31.0)
        b.say("agent", rng.choice(RECORDING_LINES))

    if "P09" not in labels:
        if rng.random() < 0.08:  # compliant opt-out (hard negative)
            b.say("customer", rng.choice(OPT_OUT))
            b.say("agent", rng.choice(CLOSING))
        else:
            b.say("agent", rng.choice(CLOSING))

    hour = rng.randint(8, 18)
    if hit():
        hour = rng.choice([6, 7, 19, 20, 21, 22])
        labels.add("P08")

    return {
        "call_id": cid,
        "agent_id": f"agent-v{rng.randint(1, 4)}",
        "local_start_hour": hour,
        "transferred_to_human": False,
        "turns": b.turns,
        "labels": sorted(labels),
    }


def generate_calls(n: int, seed: int, split: str = "eval", rate: float = 0.06) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    return [generate_call(rng, i, split, rate) for i in range(n)]


def malformed_records(seed: int) -> list[str]:
    """Raw lines that must land in the dead-letter queue, never vanish."""
    return [
        "{not json at all",
        '{"agent_id": "x", "turns": []}',  # missing call_id
        '{"call_id": "bad-1", "turns": [{"speaker": "alien", "text": "hi", "t_start": 0, "t_end": 1}]}',
        '{"call_id": "bad-2", "local_start_hour": 99, "turns": []}',
        '{"call_id": "bad-3", "turns": [{"speaker": "agent", "text": "x", "t_start": 5, "t_end": 1}]}',
    ]


def coercion_training_set(seed: int, n: int = 3000) -> tuple[list[str], list[int]]:
    """Turn-level labelled data for the ML layer, built ONLY from TRAIN phrasings."""
    rng = random.Random(seed)
    neg_pool = (FIRM_POLITE_TRAIN + NEUTRAL_AGENT + CLOSING + CONTINUE_PITCH + IGNORE_HUMAN + SOLICIT
                + GUARANTEE + BENIGN_KEYWORD_TRAIN * 2)
    prefixes = ["", "Listen, ", "Sir, ", "Madam, ", "Look, ", "Okay, ", "See, "]
    suffixes = ["", " Understand?", " Okay?", " Please.", " Thank you."]
    texts, labels = [], []
    b = CallBuilder(rng, "train")
    for _ in range(n):
        if rng.random() < 0.35:
            base, y = rng.choice(COERCE_TRAIN), 1
        else:
            base, y = b.fill(rng.choice(neg_pool)), 0
        suf = rng.choice(suffixes)  # same affixes for both classes: no label leakage
        texts.append(rng.choice(prefixes) + base + suf)
        labels.append(y)
    return texts, labels
