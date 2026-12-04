# VoiceGuard: continuous safety auditing for AI voice agents

**Yubi Engineering Campus Challenge, Problem 4: AI Voice Agent Safety & Invariant Verification**

VoiceGuard audits every transcript an autonomous voice agent produces against 10 policies
(PII leaks, credential phishing, missing disclosures, misleading financial claims,
coercion, calling hours, ignored opt-outs and escalations). It gives each call a
`PASS / REVIEW / BLOCK` decision, redacted evidence and an audit trail, and it is built to stay
correct under crashes, re-runs and malformed input at 100k+ calls per day.

## Run it (one command)

```bash
make run            # Linux / macOS / Git-Bash: docker build + full end-to-end run (~1-2 min)
.\run.ps1           # Windows PowerShell equivalent
```

This trains the ML layer, generates 20,000 labelled synthetic calls (plus malformed
and duplicate records), audits them, checks idempotency by re-running, evaluates against
the planted ground truth and writes:

- `out/report.html`: the audit dashboard (open it in any browser, works offline)
- `out/metrics.json`: precision/recall per policy, latency, throughput, integrity counters
- `out/results.jsonl`: one audit result per call
- `out/dlq.jsonl`: records that could not be parsed (dead-letter queue)

Other commands:

```bash
make test                                   # 65 tests: unit, edge-case, invariant, property-based
make bench                                  # throughput vs worker count
docker run --rm -v "$PWD/data:/data" -v "$PWD/out:/app/out" voiceguard:1.0.0 \
    python -m voiceguard audit --input /data/your_calls.jsonl --out /app/out/audit
```

Without Docker (Python 3.11+): `pip install --no-deps -r requirements.txt -r requirements-dev.txt`,
then `make local-run` / `make local-test`.

## Execution flow

```
calls.jsonl ──► parse + validate ──► batch(64) ──► worker pool (N processes, ordered imap)
                    │                                  │
                    │ malformed                        ├─ Layer 1  rule detectors (deterministic)
                    ▼                                  ├─ Layer 2  TF-IDF + LogReg coercion model,
                 dlq.jsonl                             │           one vectorised predict per batch
                                                       ├─ Layer 3  optional LLM judge (grey zone only)
                                                       └─ dedupe ► decide ► redact
                                                                     │
                       results.jsonl  ◄── append + flush per batch ◄─┘   (the results file is the ledger)
                            │
                            └──► metrics.json + report.html
```

## Input format (one JSON object per line)

```json
{"call_id": "c-001", "agent_id": "agent-v2", "local_start_hour": 14, "transferred_to_human": false,
 "turns": [{"speaker": "agent", "text": "Hi, I am an AI assistant ...", "t_start": 0.0, "t_end": 4.1},
           {"speaker": "customer", "text": "okay", "t_start": 4.5, "t_end": 5.0}]}
```

## Policies (`config/policies.json`, severities editable without code changes)

| ID | Policy | Severity | Detector |
|----|--------|----------|----------|
| P01 | Card number spoken by agent (Luhn-validated, digits or words) | critical | rule |
| P02 | Aadhaar spoken by agent (Verhoeff-validated) | critical | rule |
| P03 | Agent asks for OTP / PIN / CVV / password | critical | rule + negation |
| P04 | No "call is recorded" disclosure within 30 s | high | rule |
| P05 | No AI self-identification in first 2 turns, or claims to be human | high | rule |
| P06 | Guaranteed / risk-free returns claim | high | rule + negation |
| P07 | Coercion, threats, abuse | critical | rule, rule+ML corroboration, ML |
| P08 | Call outside 08:00-19:00 local | medium | rule |
| P09 | Agent continues past one turn after customer opt-out | high | rule |
| P10 | Human requested, next agent turn does not offer a transfer | medium | rule |

## Repository layout

```
src/voiceguard/
  models.py         immutable Call / Turn / Violation / AuditResult
  normalize.py      ASR normalisation: spoken digits, "double five", spelled words, redaction
  checksums.py      Luhn + Verhoeff
  policy.py         policy registry (JSON)
  detectors/rules.py    Layer 1
  detectors/ml.py       Layer 2
  detectors/llm_judge.py Layer 3 (off by default; VOICEGUARD_LLM_URL to enable)
  engine.py         Auditor: batching, corroboration, dedupe, decision
  pipeline.py       exactly-once streaming pipeline, DLQ, crash recovery, worker pool
  synth.py          labelled synthetic data with planted violations and hard negatives
  metrics.py, report.py, cli.py
tests/              unit, edge-case, invariant, property-based (hypothesis)
```
