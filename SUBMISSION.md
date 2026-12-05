**Submission Header:** Problem 4 – AI Voice Agent Safety & Invariant Verification
**Candidate Name:** Sairam Thiagarajan
**Institution & Roll Identifier:** VIT Chennai | 23BRS1333
**GitHub Repository Link:** https://github.com/Sairam0207/yubi
**Target Commit Hash:** f5f315ad81876422057a5cb7aaa9aa41ab83a46e

## 1. Problem Definition
At 100,000 financial-services calls a day, nobody can listen to the calls. Every call must be audited automatically against explicit policies. The audit must be exact where rules are clear, send uncertain cases to people, and never lose or double-count a call.

## 2. Solution Approach
1. Diarised transcripts arrive as JSONL.
2. Each call passes through rules, then an ML coercion model, then an optional LLM judge for grey-zone turns.
3. Output: **PASS / REVIEW / BLOCK** with redacted evidence. BLOCK means the agent version should be paused.
4. Compliance staff work from the dashboard.

**Trade-off:** Rules come first because auditors must defend every flag, and rules are exact and explainable. ML covers paraphrases. The LLM is off by default, which keeps runs offline and reproducible and limits its cost to grey-zone turns.

## 3. User Interface
`out/report.html` (works offline) shows KPIs, violations per policy, precision/recall, flag rate per agent version, integrity counters and a review queue filterable by policy.

## 4. System Architecture & Technical Approach
- **ASR normalisation:** spoken digits ("four double five"), separators, spelled-out words.
- **PII:** Luhn (cards) and Verhoeff (Aadhaar) checksums, so order ids are not flagged.
- **Negation-aware rules:** "We will *never* ask for your OTP" passes.
- **Soft-rule corroboration:** ambiguous hits ("tell your family …") are kept only if ML agrees. With no model, the system fails closed.
- **ML:** word and char-n-gram TF-IDF with logistic regression. It is deterministic, CPU-only and trains in under 0.5 s on TRAIN phrasings. It is evaluated on disjoint EVAL phrasings.
- **Batched inference:** one `predict_proba` per 64 calls.
- **Pipeline:** process pool with ordered `imap`. The append-only results file is the ledger.

## 5. Invariants, Concurrency & Edge Conditions
65 automated tests, including property-based tests (Hypothesis):
- **Conservation:** inputs = audited + DLQ + duplicates + already-done.
- **Exactly-once:** no duplicate `call_id` across re-runs. The DLQ is exactly-once too.
- **Crash-resume:** output after a crash and resume equals a clean run. Torn lines are repaired.
- **Determinism:** parallel output equals serial; batched output equals single-call.
- **Decision rules:** one violation per (call, policy, turn); rules beat ML; the decision is monotone in severity.
- **Redaction:** evidence never holds 5 or more consecutive digits.
- **Properties:** any Luhn-valid card in any spoken encoding is caught; non-Luhn numbers never are; arbitrary Unicode never crashes.
- **Edge cases:** malformed JSON, missing ids, unknown speaker, `t_end < t_start`, disclosure after 30 s, customer reading their own card.

## 6. Empirical Benchmarks
**Environment:** 2 vCPU Linux, Python 3.11.15, pinned dependencies. **Data:** 20,000 synthetic calls (seed 2026), 6% injection rate per policy, plus hard negatives.

| Metric | Value |
|---|---|
| Micro P / R / F1 | 1.000 / 0.986 / 0.993 |
| P07 coercion (out-of-sample) | P 1.000, R 0.846 |
| Throughput, 1 / 2 workers | 1,011 / 1,840 calls/s |
| Latency p50 / p99 | 0.84 / 1.44 ms |
| Batching speed-up | ~2.5× |
| `make run`, excluding image build | ~15 s |

**Caveat:** The rule policies score 100% because I designed the generator and the rules with a shared vocabulary. That shows correctness on known patterns, not generalisation. P07 is the true out-of-sample figure. Its misses are implicit threats, which is why Layer 3 exists.

## 7. Trade-Off Analysis & Scalability Limits
- **Soft-rule corroboration:** raised P07 precision from 0.22 to 1.00 at a small cost in recall.
- **File ledger:** needs no extra infrastructure and survives crashes, but the processed-id set lives in memory.
- **At 10× scale (1M calls/day, peaks of ~100 calls/s):** the bottlenecks are the single writer, the in-memory id set and the single input file. **Fix:** Kafka partitioned by `call_id`, stateless workers, and an idempotent Postgres upsert with `UNIQUE(call_id)` as the ledger. The LLM judge would sit behind a rate-limited queue.

## 8. AI Assistance Audit Log
**Tool:** Claude (Anthropic), used for scaffolding, code and tests. I reviewed every module.
1. **P10:** a transfer offer *anywhere* later in the call counted as compliance, so ignored requests were missed (recall 0.954). **Fix:** the *next* agent turn must offer the transfer.
2. **P06:** the negation filter also suppressed "no risk" and "cannot lose". **Fix:** the in-span check now applies only to conditional patterns.
3. **Ledger:** a record whose newline was lost would have corrupted the next append. **Fix:** terminate the line before appending, with a test for it.
4. **ML:** the model scored "We will *not* take police action" at 0.66, because bag-of-words ignores negation. **Fix:** added negated-threat examples to the training data only.
