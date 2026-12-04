"""Layer 2: lightweight ML classifier for coercion / abuse (P07).

Rules catch the explicit cases ("we will call the police"). Paraphrases
("people from our side will come to your society and everyone will know")
need a model. We use TF-IDF (word 1-2 grams + char 3-5 grams, robust to ASR
typos) + logistic regression:
  * CPU only, trains in ~1 s, scores ~50k turns/s -> fits the 3-minute budget
  * fully deterministic (fixed solver, no random init)
  * calibrated-ish probabilities -> a tunable threshold and a grey zone that
    can be routed to the optional LLM judge (layer 3)
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import joblib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline

from ..models import Call, Violation
from ..normalize import canonical, redact
from ..policy import PolicySet


def build_pipeline() -> Pipeline:
    features = FeatureUnion([
        ("word", TfidfVectorizer(ngram_range=(1, 2), min_df=1, sublinear_tf=True)),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2, sublinear_tf=True)),
    ])
    clf = LogisticRegression(C=4.0, class_weight="balanced", solver="liblinear", max_iter=1000)
    return Pipeline([("features", features), ("clf", clf)])


@dataclass
class CoercionClassifier:
    pipeline: Pipeline
    threshold: float = 0.5
    grey_low: float = 0.35  # [grey_low, threshold) -> optional LLM judge

    @staticmethod
    def train(texts: Sequence[str], labels: Sequence[int], threshold: float = 0.5) -> "CoercionClassifier":
        if len(set(labels)) < 2:
            raise ValueError("need both classes to train")
        pipe = build_pipeline()
        pipe.fit([canonical(t) for t in texts], np.asarray(labels))
        return CoercionClassifier(pipe, threshold)

    def proba(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros(0)
        return self.pipeline.predict_proba([canonical(t) for t in texts])[:, 1]

    def save(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        joblib.dump({"pipeline": self.pipeline, "threshold": self.threshold, "grey_low": self.grey_low}, path)

    @staticmethod
    def load(path: str | Path) -> "CoercionClassifier":
        d = joblib.load(path)  # only ever loads artifacts this project trained itself
        return CoercionClassifier(d["pipeline"], d["threshold"], d["grey_low"])

    def detect(self, call: Call, ps: PolicySet) -> tuple[list[Violation], list[tuple[int, float]]]:
        """Return (violations, grey_zone_turns)."""
        agent = call.agent_turns()
        if not agent:
            return [], []
        return self.detect_with_probs(call, self.proba([t.text for _, t in agent]), ps)

    def detect_with_probs(self, call: Call, probs: np.ndarray,
                          ps: PolicySet) -> tuple[list[Violation], list[tuple[int, float]]]:
        """Same as detect() but with probabilities computed elsewhere (batched inference)."""
        agent = call.agent_turns()
        out, grey = [], []
        for (i, t), p in zip(agent, probs):
            if p >= self.threshold:
                out.append(Violation(call.call_id, "P07", i, ps["P07"].severity, "ml", redact(t.text)))
            elif p >= self.grey_low:
                grey.append((i, float(p)))
        return out, grey
