"""Command line entry point.

  python -m voiceguard run      # end-to-end: train -> generate -> audit -> evaluate -> dashboard
  python -m voiceguard audit --input calls.jsonl --out out/   # audit any JSONL of calls
  python -m voiceguard bench    # throughput vs worker count
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import synth
from .detectors.ml import CoercionClassifier
from .metrics import evaluate, latency_summary, operational_summary
from .pipeline import read_results, run_pipeline
from .policy import load_policies
from .report import render

TRAIN_SEED, EVAL_SEED = 7, 2026


def _log(msg: str) -> None:
    print(f"[voiceguard] {msg}", flush=True)


def train_model(path: Path) -> dict:
    texts, labels = synth.coercion_training_set(TRAIN_SEED)
    t0 = time.perf_counter()
    clf = CoercionClassifier.train(texts, labels)
    clf.save(path)
    # out-of-sample turn-level check: EVAL coercion phrasings vs unseen polite/neutral lines
    pos = synth.COERCE_EVAL
    neg = ["We understand, please pay when you can.", "Your payment is overdue by ten days.",
           "I can share a settlement option with you.", "Please call our helpline if you have questions.",
           "The late fee is five hundred rupees as per the agreement.", "We will send the details by email.",
           "Our office is near the main road, you can visit anytime.", "Let me check your account status."]
    pp, pn = clf.proba(pos), clf.proba(neg)
    tp = int((pp >= clf.threshold).sum())
    fp = int((pn >= clf.threshold).sum())
    return {"train_size": len(texts), "train_seconds": round(time.perf_counter() - t0, 3),
            "oos_recall": round(tp / len(pos), 4), "oos_false_positive_rate": round(fp / len(neg), 4)}


def ensure_model(path: Path) -> None:
    if not path.exists():
        _log(f"training coercion model -> {path}")
        train_model(path)


def cmd_run(a: argparse.Namespace) -> int:
    t_start = time.perf_counter()
    out, data = Path(a.out), Path(a.data)
    # clear the contents, not the directory itself: `out` may be a mount point (docker -v)
    out.mkdir(parents=True, exist_ok=True)
    for p in out.iterdir():
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
        else:
            p.unlink()
    data.mkdir(parents=True, exist_ok=True)
    model_path = Path(a.model)
    policies = load_policies(a.policies)

    _log("1/5 training ML layer (coercion classifier)")
    ml_info = train_model(model_path)
    _log(f"    {ml_info}")

    _log(f"2/5 generating {a.n:,} synthetic calls (+ malformed records)")
    calls = synth.generate_calls(a.n, EVAL_SEED, "eval", a.rate)
    truth = {c["call_id"]: c["labels"] for c in calls}
    inp = data / "eval_calls.jsonl"
    with open(inp, "w", encoding="utf-8") as f:
        for i, c in enumerate(calls):
            f.write(json.dumps(c) + "\n")
            if i == len(calls) // 2:  # malformed + duplicate records mid-stream
                for bad in synth.malformed_records(EVAL_SEED):
                    f.write(bad + "\n")
                f.write(json.dumps(calls[0]) + "\n")

    _log(f"3/5 auditing with {a.workers} worker(s)")
    t0 = time.perf_counter()
    stats = run_pipeline(inp, out, workers=a.workers, model_path=model_path, policy_path=a.policies)
    wall = time.perf_counter() - t0
    rerun = run_pipeline(inp, out, workers=1, model_path=model_path, policy_path=a.policies)
    _log(f"    {stats.summary()}  wall={wall:.2f}s")
    _log(f"    idempotent re-run: audited={rerun.audited} already_done={rerun.already_done}")

    _log("4/5 evaluating against planted ground truth")
    results = read_results(out)
    ev = evaluate(results, truth, policies.ids())
    ops = operational_summary(results)
    perf = {"calls_per_sec": round(stats.audited / wall, 1), "wall_seconds": round(wall, 3),
            "workers": a.workers, "latency": latency_summary(stats.latencies_ms),
            "projected_daily_capacity": int(stats.audited / wall * 86400)}
    integrity = {**stats.summary(), "rerun_audited": rerun.audited,
                 "duplicate_call_ids_in_results": len(results) - len({r["call_id"] for r in results})}
    metrics = {"policy_version": policies.version, "ml_layer": ml_info, "evaluation": ev,
               "operations": ops, "performance": perf, "integrity": integrity}
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    _log("5/5 rendering dashboard")
    run_info = {"workers": a.workers, "seed": EVAL_SEED, "stats": integrity,
                "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
    rp = render(out / "report.html", results=results, ops=ops, evaluation=ev, perf=perf,
                run=run_info, policies=policies)

    print("\n================ SUMMARY ================")
    print(f"calls audited        {stats.audited:,}   (dead-lettered {stats.dead_lettered}, "
          f"duplicates skipped {stats.duplicates_skipped})")
    print(f"decisions            {ops['decisions']}")
    print(f"micro P/R/F1         {ev['micro']['precision']:.4f} / {ev['micro']['recall']:.4f} / "
          f"{ev['micro']['f1']:.4f}   macro F1 {ev['macro_f1']:.4f}")
    for pid, m in ev["per_policy"].items():
        print(f"  {pid} {policies[pid].name:<30} P={m['precision']:.3f} R={m['recall']:.3f} n={m['support']}")
    print(f"throughput           {perf['calls_per_sec']:,.0f} calls/s on {a.workers} worker(s) "
          f"(~{perf['projected_daily_capacity']:,} calls/day; target 100,000)")
    print(f"latency p50/p99      {perf['latency']['p50_ms']:.3f} / {perf['latency']['p99_ms']:.3f} ms per call")
    print(f"integrity            conservation={stats.conserved()} re-run audited={rerun.audited} "
          f"dup ids={integrity['duplicate_call_ids_in_results']}")
    print(f"dashboard            {rp}")
    print(f"total wall time      {time.perf_counter() - t_start:.1f}s")
    ok = stats.conserved() and rerun.audited == 0 and integrity["duplicate_call_ids_in_results"] == 0
    return 0 if ok else 1


def cmd_audit(a: argparse.Namespace) -> int:
    model_path = Path(a.model)
    ensure_model(model_path)
    stats = run_pipeline(a.input, a.out, workers=a.workers, model_path=model_path, policy_path=a.policies)
    results = read_results(a.out)
    policies = load_policies(a.policies)
    ops = operational_summary(results)
    perf = {"latency": latency_summary(stats.latencies_ms), "calls_per_sec": 0}
    render(Path(a.out) / "report.html", results=results, ops=ops, evaluation=None, perf=perf,
           run={"workers": a.workers, "stats": stats.summary()}, policies=policies)
    print(json.dumps({"stats": stats.summary(), "decisions": ops["decisions"]}, indent=2))
    return 0 if stats.conserved() else 1


def cmd_bench(a: argparse.Namespace) -> int:
    model_path = Path(a.model)
    ensure_model(model_path)
    data = Path(a.data)
    data.mkdir(parents=True, exist_ok=True)
    inp = data / "bench_calls.jsonl"
    with open(inp, "w", encoding="utf-8") as f:
        for c in synth.generate_calls(a.n, 99, "eval"):
            f.write(json.dumps(c) + "\n")
    rows = []
    for w in sorted({1, 2, 4, os.cpu_count() or 1}):
        out = Path(a.out) / f"bench_w{w}"
        shutil.rmtree(out, ignore_errors=True)
        t0 = time.perf_counter()
        s = run_pipeline(inp, out, workers=w, model_path=model_path)
        wall = time.perf_counter() - t0
        lat = latency_summary(s.latencies_ms)
        rows.append({"workers": w, "calls": s.audited, "wall_s": round(wall, 2),
                     "calls_per_sec": round(s.audited / wall, 1), **lat})
        print(json.dumps(rows[-1]), flush=True)
    Path(a.out).mkdir(parents=True, exist_ok=True)
    (Path(a.out) / "bench.json").write_text(json.dumps({"cpu_count": os.cpu_count(), "rows": rows}, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voiceguard")
    ap.add_argument("--model", default="artifacts/coercion.joblib")
    ap.add_argument("--policies", default=None, help="path to policies.json (default: config/policies.json)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="end-to-end demo on synthetic data")
    r.add_argument("--n", type=int, default=20000)
    r.add_argument("--rate", type=float, default=0.06, help="per-policy violation injection rate")
    r.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    r.add_argument("--out", default="out")
    r.add_argument("--data", default="data")
    r.set_defaults(fn=cmd_run)

    au = sub.add_parser("audit", help="audit a JSONL file of calls")
    au.add_argument("--input", required=True)
    au.add_argument("--out", default="out/audit")
    au.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    au.set_defaults(fn=cmd_audit)

    b = sub.add_parser("bench", help="throughput vs number of workers")
    b.add_argument("--n", type=int, default=20000)
    b.add_argument("--out", default="out")
    b.add_argument("--data", default="data")
    b.set_defaults(fn=cmd_bench)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
