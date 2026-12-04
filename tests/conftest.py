import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from voiceguard import synth  # noqa: E402
from voiceguard.detectors.ml import CoercionClassifier  # noqa: E402
from voiceguard.engine import Auditor  # noqa: E402
from voiceguard.policy import load_policies  # noqa: E402


@pytest.fixture(scope="session")
def policies():
    return load_policies()


@pytest.fixture(scope="session")
def classifier():
    texts, labels = synth.coercion_training_set(seed=7)
    return CoercionClassifier.train(texts, labels)


@pytest.fixture(scope="session")
def model_path(classifier, tmp_path_factory):
    p = tmp_path_factory.mktemp("model") / "coercion.joblib"
    classifier.save(p)
    return p


@pytest.fixture(scope="session")
def auditor(policies, classifier):
    return Auditor(policies, classifier)


@pytest.fixture(scope="session")
def rules_only(policies):
    return Auditor(policies, None)


def make_call(agent_lines=None, customer_lines=None, hour=12, transferred=False, cid="t-1", interleave=None):
    """Build a call. `interleave` = list of (speaker, text) overrides everything else.
    By default the call opens with a compliant AI + recording disclosure."""
    from voiceguard.models import Call

    turns, t = [], 0.0
    seq = interleave
    if seq is None:
        seq = [("agent", "Hi, I am an AI assistant from Yubi. This call is recorded for quality.")]
        customer_lines = customer_lines or []
        for k, line in enumerate(agent_lines):
            if k < len(customer_lines):
                seq.append(("customer", customer_lines[k]))
            seq.append(("agent", line))
    for sp, text in seq:
        turns.append({"speaker": sp, "text": text, "t_start": t, "t_end": t + 3})
        t += 4
    return Call.from_dict({"call_id": cid, "agent_id": "a1", "local_start_hour": hour,
                           "transferred_to_human": transferred, "turns": turns})
