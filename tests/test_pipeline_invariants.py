"""Pipeline guarantees: conservation, exactly-once, crash recovery, ordering."""
import json

import pytest

from voiceguard import synth
from voiceguard.pipeline import DLQ, RESULTS, read_results, run_pipeline


@pytest.fixture()
def dataset(tmp_path):
    calls = synth.generate_calls(600, seed=5, rate=0.1)
    p = tmp_path / "in.jsonl"
    with open(p, "w") as f:
        for i, c in enumerate(calls):
            f.write(json.dumps(c) + "\n")
            if i == 300:
                for bad in synth.malformed_records(0):
                    f.write(bad + "\n")
                f.write(json.dumps(calls[10]) + "\n")  # duplicate
                f.write("\n")                          # blank line is ignored
    return p, calls


def _ids(out):
    return [r["call_id"] for r in read_results(out)]


def _strip(rs):
    return [{k: v for k, v in r.items() if k != "latency_ms"} for r in rs]


def test_conservation_and_dlq(dataset, tmp_path, model_path):
    inp, calls = dataset
    s = run_pipeline(inp, tmp_path / "o", model_path=model_path)
    assert s.conserved()
    assert s.audited == 600 and s.dead_lettered == 5 and s.duplicates_skipped == 1
    dlq = (tmp_path / "o" / DLQ).read_text().splitlines()
    assert len(dlq) == 5 and all("error" in json.loads(x) for x in dlq)


def test_exactly_once_across_reruns(dataset, tmp_path, model_path):
    inp, _ = dataset
    out = tmp_path / "o"
    run_pipeline(inp, out, model_path=model_path)
    first = read_results(out)
    s2 = run_pipeline(inp, out, model_path=model_path)
    assert s2.audited == 0 and s2.dead_lettered == 0
    assert read_results(out) == first
    ids = _ids(out)
    assert len(ids) == len(set(ids)) == 600
    assert len((out / DLQ).read_text().splitlines()) == 5  # DLQ is also exactly-once


def test_crash_and_resume_equals_clean_run(dataset, tmp_path, model_path):
    inp, _ = dataset
    clean, crashy = tmp_path / "clean", tmp_path / "crashy"
    run_pipeline(inp, clean, model_path=model_path)
    run_pipeline(inp, crashy, model_path=model_path, max_records=137)   # "crash" #1
    run_pipeline(inp, crashy, model_path=model_path, max_records=200)   # "crash" #2
    s = run_pipeline(inp, crashy, model_path=model_path)                # finish
    assert s.conserved()
    assert _strip(read_results(crashy)) == _strip(read_results(clean))


def test_torn_write_is_repaired(dataset, tmp_path, model_path):
    inp, _ = dataset
    out = tmp_path / "o"
    run_pipeline(inp, out, model_path=model_path, max_records=50)
    res = out / RESULTS
    raw = res.read_bytes()
    res.write_bytes(raw[:-40])  # kill -9 in the middle of writing the last record
    s = run_pipeline(inp, out, model_path=model_path)
    assert s.torn_lines_repaired == 1
    ids = _ids(out)
    assert len(ids) == len(set(ids)) == 600


def test_missing_trailing_newline_is_handled(dataset, tmp_path, model_path):
    inp, _ = dataset
    out = tmp_path / "o"
    run_pipeline(inp, out, model_path=model_path, max_records=20)
    res = out / RESULTS
    res.write_bytes(res.read_bytes().rstrip(b"\n"))
    run_pipeline(inp, out, model_path=model_path)
    assert len(_ids(out)) == 600


def test_parallel_output_identical_to_serial(dataset, tmp_path, model_path):
    inp, _ = dataset
    run_pipeline(inp, tmp_path / "s", model_path=model_path, workers=1)
    run_pipeline(inp, tmp_path / "p", model_path=model_path, workers=3, batch_size=17)
    assert _strip(read_results(tmp_path / "p")) == _strip(read_results(tmp_path / "s"))


def test_labels_never_reach_auditor(dataset, tmp_path, model_path):
    inp, _ = dataset
    run_pipeline(inp, tmp_path / "o", model_path=model_path)
    assert all("labels" not in r for r in read_results(tmp_path / "o"))
