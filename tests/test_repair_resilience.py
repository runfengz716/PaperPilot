"""Local fault injection for the approval and collection boundaries."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from paper_triage import collection, engine, paper_collector, storage
from paper_triage.collection_verifier import entry, feed
from paper_triage.fixtures import CLEAN
from paper_triage.runtime_tools import build_registry


def verifier(work):
    return {"passed": (work / "collector.py").read_text(encoding="utf-8") == CLEAN}


def test_lock_released_after_process_crash(tmp_path):
    script = """
from paper_triage.storage import run_lock
from pathlib import Path
import os, sys
with run_lock(Path(sys.argv[1])):
    os._exit(42)
"""
    env = dict(os.environ, PYTHONPATH=str(Path(storage.__file__).resolve().parents[1]))
    result = subprocess.run([sys.executable, "-c", script, str(tmp_path)], env=env, timeout=15, check=False)
    assert result.returncode == 42
    with storage.run_lock(tmp_path), pytest.raises(RuntimeError), storage.run_lock(tmp_path):
        pytest.fail("second lock unexpectedly acquired")


def test_concurrent_writes_are_atomic(tmp_path):
    path = tmp_path / "shared.json"
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda i: storage.write_json(path, {"value": [i] * 100}), range(50)))
    values = json.loads(path.read_text())["value"]
    assert len(values) == 100 and len(set(values)) == 1
    assert not list(tmp_path.glob("*.tmp"))


@pytest.fixture
def outputs(tmp_path):
    cfg = {"start_date": "2026-12-01", "end_date": "2026-12-31", "max_results": 5, "categories": ["cs.AI"]}
    paper_collector.collect(cfg, tmp_path, fetch=lambda *_: feed([entry()]))
    return cfg


@pytest.mark.parametrize("fault", ["fallback", "unconfirmed", "title", "count", "type"])
def test_inconsistent_results_never_qualify_for_promotion(tmp_path, outputs, fault):
    path = tmp_path / "metrics.json"
    info = json.loads(path.read_text())
    if fault == "fallback":
        for ext in ("csv", "json"):
            target = tmp_path / f"papers.{ext}"
            target.write_bytes(target.read_bytes().replace(b"arXiv API", b"Hugging Face Daily Papers"))
    elif fault == "title":
        target = tmp_path / "papers.csv"
        target.write_bytes(target.read_bytes().replace(b"A paper", b"Stale title"))
    elif fault == "unconfirmed":
        info["requests"] = 0
    elif fault == "count":
        info["count"] = True
    else:
        target = tmp_path / "papers.json"
        rows = json.loads(target.read_text())
        rows[0]["authors"] = [None]
        target.write_text(json.dumps(rows))
    path.write_text(json.dumps(info))
    assert collection.inspect_output(tmp_path, outputs, 0, "")[0] == "quality"


def test_generated_windows_line_endings_round_trip(tmp_path):
    run = engine.create_run("mixed", "offline", tmp_path)
    folder, state = storage.load_run(run, tmp_path)
    registry = build_registry(folder, state, verifier)
    registry.execute("run_tests", {})
    registry.execute(
        "propose_repair",
        {"path": "collector.py", "diagnosis": "test", "content": CLEAN.replace("\n", "\r\n")},
    )
    storage.save_run(folder, state)
    assert engine.approve(run, state["proposal_id"], tmp_path, verifier)["status"] == "verified"
    assert engine.rollback(run, tmp_path)["status"] == "rolled_back"


def test_stale_verification_does_not_enable_repair(tmp_path):
    run = engine.create_run("mixed", "offline", tmp_path)
    folder, state = storage.load_run(run, tmp_path)
    registry = build_registry(folder, state, verifier)
    registry.execute("run_tests", {})
    (folder / "workspace/collector.py").write_text("# externally edited\n", encoding="utf-8")
    assert registry.execute(
        "propose_repair", {"path": "collector.py", "diagnosis": "test", "content": CLEAN}
    ).startswith("ERROR:")
    assert not state["approvals"]


def test_interrupt_before_apply_preserves_original_and_requires_new_approval(tmp_path, monkeypatch):
    run = engine.create_run("mixed", "offline", tmp_path)
    state = engine.diagnose(run, tmp_path, verifier=verifier)
    candidate = tmp_path / run / "workspace/collector.py"
    old = candidate.read_bytes()
    replace = os.replace

    def stop(src, dst):
        if Path(dst) == candidate:
            raise OSError("disk unavailable")
        replace(src, dst)

    with monkeypatch.context() as m:
        m.setattr(os, "replace", stop)
        with pytest.raises(OSError):
            engine.approve(run, state["proposal_id"], tmp_path, verifier)
    assert candidate.read_bytes() == old
    restored = engine.reverify(run, tmp_path, verifier)
    assert restored["status"] == "awaiting_approval" and not restored["approvals"]
    assert engine.approve(run, restored["proposal_id"], tmp_path, verifier)["status"] == "verified"
