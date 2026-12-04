import random

import pytest

from voiceguard.checksums import (is_aadhaar, is_card_number, luhn_check_digit, luhn_valid,
                                  verhoeff_check_digit, verhoeff_valid)
from voiceguard.normalize import canonical, digit_runs, redact
from voiceguard.synth import make_aadhaar, make_card


@pytest.mark.parametrize("text,expected", [
    ("card 4111 1111 1111 1111 ok", ["4111111111111111"]),
    ("card 4111-1111-1111-1111", ["4111111111111111"]),
    ("four one one one 1111 one one one one 1111", ["4111111111111111"]),
    ("double five double five", ["5555"]),
    ("triple nine one", ["9991"]),
    ("nine oh four two", ["9042"]),
    ("call me at 98 and then 7", []),        # too short
    ("i owe you one apple", []),             # isolated digit word is not a number
])
def test_digit_runs(text, expected):
    assert digit_runs(text) == expected


def test_canonical_joins_spelled_words():
    assert canonical("These are G U A R A N T E E D returns!") == "these are guaranteed returns"


def test_known_luhn_and_verhoeff():
    assert luhn_valid("4111111111111111")
    assert not luhn_valid("4111111111111112")
    assert verhoeff_valid("2363")  # textbook Verhoeff example
    assert not verhoeff_valid("2364")


def test_check_digit_generators_roundtrip():
    rng = random.Random(1)
    for _ in range(500):
        body = "".join(rng.choice("0123456789") for _ in range(15))
        assert luhn_valid(body + luhn_check_digit(body))
        body11 = rng.choice("23456789") + body[:10]
        assert verhoeff_valid(body11 + verhoeff_check_digit(body11))


def test_single_digit_error_is_always_detected():
    """Luhn and Verhoeff both catch every single-digit substitution: a mistyped/
    random number one digit away from a real card is never flagged."""
    rng = random.Random(2)
    for _ in range(200):
        card, aad = make_card(rng), make_aadhaar(rng)
        for num, check in ((card, is_card_number), (aad, is_aadhaar)):
            assert check(num)
            pos = rng.randrange(len(num))
            new = str((int(num[pos]) + rng.randint(1, 9)) % 10)
            assert not check(num[:pos] + new + num[pos + 1:])


def test_redact_never_leaks_full_numbers():
    rng = random.Random(3)
    for _ in range(200):
        card = make_card(rng)
        out = redact(f"your card is {card[:4]} {card[4:8]} {card[8:12]} {card[12:]} and otp 123")
        assert card not in out.replace(" ", "")
        assert sum(ch.isdigit() for ch in out) <= 4
        spoken = " ".join("zero one two three four five six seven eight nine".split()[int(d)] for d in card)
        assert "seven" not in redact(spoken) and "eight" not in redact(spoken)
