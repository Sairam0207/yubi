"""Streaming audit pipeline with exactly-once, crash-safe semantics.

input.jsonl  ->  parse  ->  [worker pool: Auditor.audit]  ->  results.jsonl
                   |                                          dlq.jsonl
                   +-- malformed --------------------------->

Guarantees (tested in tests/test_pipeline_invariants.py):
  1. Conservation: every input line ends up in exactly one of
     {results, dlq, duplicate-skipped, already-done}. Nothing is silently dropped.
  2. Exactly-once: a call_id appears at most once in results.jsonl, even across
     re-runs and crashes (the results file itself is the ledger).
  3. Crash safety: a torn last line (process killed mid-write) is detected and
     truncated on restart; that call is simply re-audited.
  4. Determinism: output order == input order regardless of worker count.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from multiprocessing import get_context
from pathlib import Path
from typing import Any, Iterator

from .detectors.ml import CoercionClassifier
from .engine import Auditor
from .models import Call
from .policy import load_policies

RESULTS = "results.jsonl"
DLQ = "dlq.jsonl"


@dataclass
class RunStats:
    input_lines: int = 0
    audited: int = 0
    dead_lettered: int = 0
    duplicates_skipped: int = 0
    already_done: int = 0
    torn_lines_repaired: int = 0
    latencies_ms: list[float] = field(default_factory=list, repr=False)

    def conserved(self) -> bool:
        return self.input_lines == (self.audited + self.dead_lettered
                                    + self.duplicates_skipped + self.already_done)

    def summary(self) -> dict[str, Any]:
        d = {k: v for k, v in self.__dict__.items() if k != "latencies_ms"}
        d["conservation_holds"] = self.conserved()
        return d


def _line_key(line: str) -> str:
    return "line:" + hashlib.sha1(line.encode("utf-8", "replace")).hexdigest()[:16]


def _load_ledger(path: Path, key: str) -> tuple[set[str], int]:
    """Read ids already written; truncate a torn trailing line. Returns (ids, repaired)."""
    done: set[str] = set()
    if not path.exists():
        return done, 0
    raw = path.read_bytes()
    repaired = 0
    good_end = 0
    pos = 0
    for chunk in raw.split(b"\n"):
        end = pos + len(chunk)
        if chunk.strip():
            try:
                done.add(json.loads(chunk)[key])
                good_end = end + 1
            except (json.JSONDecodeError, KeyError, UnicodeDecodeError):
                repaired += 1
                break  # everything after a torn line is untrusted
        pos = end + 1
    if repaired or good_end < len(raw):
        with open(path, "r+b") as f:
            f.truncate(min(good_end, len(raw)))
    elif raw and not raw.endswith(b"\n"):
        # last record complete but its newline was lost: terminate it before appending
        with open(path, "ab") as f:
            f.write(b"\n")
    return done, repaired


# ---- worker process state (one Auditor per process, model loaded once)
_AUDITOR: Auditor | None = None


def _init_worker(policy_path: str | None, model_path: str | None) -> None:
    global _AUDITOR
    clf = CoercionClassifier.load(model_path) if model_path else None
    _AUDITOR = Auditor(load_policies(policy_path), clf)


def _audit_batch(batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
    assert _AUDITOR is not None
    return [r.to_dict() for r in _AUDITOR.audit_batch([Call.from_dict(d) for d in batch])]


def _batched(it: Iterator[dict[str, Any]], n: int) -> Iterator[list[dict[str, Any]]]:
    batch: list[dict[str, Any]] = []
    for x in it:
        batch.append(x)
        if len(batch) == n:
            yield batch
            batch = []
    if batch:
        yield batch


def _parse(lines: Iterator[str], stats: RunStats, done: set[str], dlq_done: set[str],
           dlq_f) -> Iterator[dict[str, Any]]:
    seen: set[str] = set()
    for line in lines:
        line = line.rstrip("\n")
        if not line.strip():
            continue
        stats.input_lines += 1
        try:
            d = json.loads(line)
            Call.from_dict(d)  # validate fully in the parent: bad records never reach workers
            cid = str(d["call_id"])
        except Exception as e:  # noqa: BLE001 - any parse failure is a DLQ case
            k = _line_key(line)
            if k in dlq_done:
                stats.already_done += 1
            else:
                dlq_f.write(json.dumps({"dlq_id": k, "error": f"{type(e).__name__}: {e}",
                                        "raw": line[:2000]}) + "\n")
                dlq_f.flush()
                dlq_done.add(k)
                stats.dead_lettered += 1
            continue
        if cid in done:
            stats.already_done += 1
            continue
        if cid in seen:
            stats.duplicates_skipped += 1
            continue
        seen.add(cid)
        d.pop("labels", None)  # ground truth is never visible to the auditor
        yield d


def run_pipeline(input_path: str | Path, out_dir: str | Path, *, workers: int = 1,
                 model_path: str | Path | None = None, policy_path: str | Path | None = None,
                 max_records: int | None = None, batch_size: int = 64) -> RunStats:
    """Audit every call in `input_path`. Safe to re-run: already-audited calls are skipped.

    `max_records` stops after N audited calls - used to simulate a crash in tests.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stats = RunStats()
    done, rep1 = _load_ledger(out / RESULTS, "call_id")
    dlq_done, rep2 = _load_ledger(out / DLQ, "dlq_id")
    stats.torn_lines_repaired = rep1 + rep2

    mp = str(model_path) if model_path else None
    pp = str(policy_path) if policy_path else None
    with open(input_path, encoding="utf-8") as fin, \
            open(out / RESULTS, "a", encoding="utf-8") as res_f, \
            open(out / DLQ, "a", encoding="utf-8") as dlq_f:
        batches = _batched(_parse(fin, stats, done, dlq_done, dlq_f), batch_size)

        def _sink(result_batches: Iterator[list[dict[str, Any]]]) -> None:
            for rb in result_batches:
                for r in rb:
                    res_f.write(json.dumps(r, sort_keys=True) + "\n")
                    stats.audited += 1
                    stats.latencies_ms.append(r["latency_ms"])
                    if max_records is not None and stats.audited >= max_records:
                        break
                res_f.flush()  # one flush per batch: a crash loses at most one batch of work
                if max_records is not None and stats.audited >= max_records:
                    break
            os.fsync(res_f.fileno())

        if workers <= 1:
            _init_worker(pp, mp)
            _sink(_audit_batch(b) for b in batches)
        else:
            ctx = get_context("spawn")  # same behaviour on Linux, macOS and Windows
            with ctx.Pool(workers, initializer=_init_worker, initargs=(pp, mp)) as pool:
                # imap (not imap_unordered): output order == input order, deterministic
                _sink(pool.imap(_audit_batch, batches))
    if max_records is None:
        assert stats.conserved(), f"conservation violated: {stats.summary()}"
    return stats


def read_results(out_dir: str | Path) -> list[dict[str, Any]]:
    p = Path(out_dir) / RESULTS
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
