import json
import sys
import urllib.error
from datetime import date
from io import BytesIO

import pytest
from mini_harness.llm import ModelReply

from paper_triage import collection as c
from paper_triage import paper_collector as pc
from paper_triage.collection_verifier import entry, feed
from paper_triage.engine import approve, rollback
from paper_triage.model import ScriptedDemo
from paper_triage.storage import load_run


@pytest.fixture
def cfg():
    return dict(
        start_date="2026-12-06",
        end_date="2026-12-12",
        max_results=50,
        categories=["cs.AI", "cs.LG", "cs.CL"],
        fallback=True,
    )


def test_default_scope():
    config = c.config_for()
    assert (date.fromisoformat(config["end_date"]) - date.fromisoformat(config["start_date"])).days == 6
    assert config["max_results"] == 50 and "cs.AI" in config["categories"]
    with pytest.raises(ValueError):
        c.config_for(0)


def test_empty_and_partial_are_distinct(tmp_path, cfg):
    pc.collect(cfg, tmp_path, fetch=lambda *_: feed([]))
    assert c.inspect_output(tmp_path, cfg, 0, "")[0] == "empty"
    pc.collect(cfg, tmp_path, fetch=lambda *_: feed([], 20))
    assert c.inspect_output(tmp_path, cfg, 0, "")[0] == "quality"


def test_cross_check_and_duplicates(tmp_path, cfg):
    pc.collect(cfg, tmp_path, fetch=lambda *_: feed([entry()]))
    assert c.inspect_output(tmp_path, cfg, 0, "")[0] == "ok"
    file = tmp_path / "papers.json"
    data = json.loads(file.read_text())
    file.write_text(json.dumps(data + data))
    kind, issues, _ = c.inspect_output(tmp_path, cfg, 0, "")
    assert kind == "quality" and len(issues) >= 2


def test_fallback_keeps_provenance_and_filters_date(tmp_path, cfg, monkeypatch):
    def fail(*args):
        raise urllib.error.HTTPError("https://export.arxiv.org", 429, "limit", {}, None)

    def daily(*args, **kwargs):
        data = [
            {
                "paper": dict(
                    id=ident,
                    publishedAt=day + "T00:00:00Z",
                    authors=[{"name": "Test"}],
                    title="Title",
                    summary="Abstract",
                )
            }
            for ident, day in [("2612.12345", "2026-12-10"), ("2612.11111", "2026-12-02")]
        ]
        return BytesIO(json.dumps(data).encode())

    monkeypatch.setattr(pc.urllib.request, "urlopen", daily)
    rows = pc.collect(cfg, tmp_path, fetch=fail, pause=lambda _: None)
    assert len(rows) == 1 and rows[0]["source"] == "Hugging Face Daily Papers"
    assert c.inspect_output(tmp_path, cfg, 0, "")[0] == "fallback"


def test_network_fails_without_code_patch(tmp_path, cfg, monkeypatch):
    class Client:
        name = "fake"

        def complete(self, messages, tools):
            assert "secret@example.org" not in str(messages)
            assert tools is None
            return ModelReply("建议等待限流解除")

    def bad(folder, out, patched):
        (folder / "workspace/run.log").write_text("secret@example.org HTTPError: HTTP Error 429")
        return 1

    monkeypatch.setattr(c, "run_worker", bad)
    s = c.start_collection(cfg, tmp_path, model=Client())
    assert s["collection"]["kind"] == "network"
    assert "等待限流" in s["collection"]["advice"]
    assert not s.get("proposal_id")


def test_worker_timeout_kills_process(tmp_path):
    result = c.worker([sys.executable, "-c", "import time;time.sleep(10)"], tmp_path, tmp_path / "log", 0.3)
    assert result == 124


def test_status_uses_artifacts_not_exit_code(tmp_path, cfg, monkeypatch):
    def ok(folder, out, patched):
        (folder / "workspace/run.log").write_text("done")
        return 0

    monkeypatch.setattr(c, "run_worker", ok)
    s = c.start_collection(cfg, tmp_path, ai=False)
    assert s["collection"]["kind"] == "quality"
    assert (tmp_path / s["id"] / "report.md").exists()


def test_only_approved_patch_can_be_verified(tmp_path, cfg, monkeypatch):
    calls = []

    def run(folder, out, patched):
        calls.append(patched)
        (folder / "workspace/run.log").write_text("ok" if patched else "Traceback (most recent call last)")
        if not patched:
            return 1
        pc.collect(cfg, out, fetch=lambda *_: feed([entry()]))
        return 0

    monkeypatch.setattr(c, "run_worker", run)
    monkeypatch.setattr(
        c, "verify_collector", lambda work: {"passed": len(calls) > 0, "total": 6, "tests": []}
    )
    s = c.start_collection(cfg, tmp_path, model=ScriptedDemo())
    folder, _ = load_run(s["id"], tmp_path)
    assert s["status"] == "awaiting_approval" and calls == [False]
    assert (folder / "workspace/collector.py").read_bytes() == (folder / "original.py").read_bytes()
    s = approve(s["id"], s["proposal_id"], tmp_path)
    assert s["status"] == "verified" and calls == [False, True]
    assert s["collection"]["count"] == 1
    rollback(s["id"], tmp_path)
    assert (folder / "workspace/collector.py").read_text(encoding="utf-8") == c.SOURCE.read_text(
        encoding="utf-8"
    )


def test_legacy_zero_exit_failure(tmp_path, cfg, monkeypatch):
    from paper_triage import signals

    (tmp_path / "信号源信息.csv").write_text("name\nTest\n", encoding="utf-8")
    (tmp_path / "get_arxiv_latest_v1114.py").write_text("print('无法连接到 arXiv')", encoding="utf-8")
    monkeypatch.setenv("PAPER_SIGNAL_DIR", str(tmp_path))
    monkeypatch.setenv("PAPER_SIGNAL_PYTHON", sys.executable)
    s = c.start_collection(cfg, tmp_path, legacy=True, ai=False)
    assert s["collection"]["kind"] == "network"
    assert not (tmp_path / s["id"] / "output/信号源信息.csv").exists()
    assert signals.LEGACY != tmp_path
