"""Reproducible planner, storage, external API and failure-mode regressions."""

import sqlite3
import time
from datetime import date

import pytest

from paper_triage import workbench as wb
from paper_triage import retrieval as rt
from paper_triage.analysis_agents import _grounded
from paper_triage.dispatcher import plan_request


def plan(q, prev=None, **options):
    return plan_request({"question": q, **options}, prev or {}, None, lambda _: None, date(2026, 12, 20))


def sample(i):
    return {
        "id": f"2612.{i:05d}",
        "title": f"Agent {i}",
        "published": f"2026-12-{i:02d}",
        "abstract": "We study multi-agent planning and evaluation.",
        "categories": ["cs.LG"],
        "authors": ["Example"],
        "updated": "",
    }


def run(s, **options):
    rid = s.command("research", {"question": "机器学习日报", "source": "library", "ai": False, **options})[
        "id"
    ]
    start = time.monotonic()
    while s.active and time.monotonic() - start < 6:
        time.sleep(0.02)
    assert s.active is None
    return s.get(rid)


@pytest.mark.parametrize(
    "q,n", [("最近十四天机器学习", 14), ("最近三十天", 30), ("近两周", 14), ("最近十一周", 77)]
)
def test_window(q, n):
    assert plan(q)["days"] == n
    assert plan(q, days=5)["days"] == 5


def test_numbered_followup():
    prev = {"result": {"topics": [], "ranking": [sample(i) for i in range(1, 13)]}}
    assert plan("第 2 篇的研究方向", prev)["ids"] == ["2612.00002"]
    assert plan("第十一篇", prev)["ids"] == ["2612.00011"]
    for q in ("第0篇", "第 15 篇", "第1篇和第2篇", "第1个方向"):
        with pytest.raises(ValueError):
            plan(q, prev)
    with pytest.raises(ValueError):
        plan("第二篇")
    for q in ("第1和第2篇", "第1、2篇", "第1至3篇", "第1篇和2篇"):
        with pytest.raises(ValueError, match="知识库"):
            plan(q, prev)


@pytest.mark.parametrize("bad", ["false", 1, {}, None])
def test_cannot_enable_paid_api_with_ambiguous_flag(bad):
    with pytest.raises(ValueError):
        plan("demo", ai=bad)


def test_limit_after_merge_both_windows(tmp_path):
    logs = []
    p = plan("两周机器学习", source="library", limit=2, days=5)
    rows = rt.Retriever(tmp_path, lambda _: None, logs.append).collect(p, [sample(i) for i in range(10, 21)])
    assert [r["id"] for r in rows] == [sample(i)["id"] for i in [20, 19, 15, 14]]
    assert len([x for x in logs if "检索上限" in x]) == 2


def test_partial_and_repaired_cache(tmp_path, monkeypatch):
    calls = []

    def source(params):
        calls.append(params["start"])
        return {"rows": [sample(20)], "total": 1, "count": 1}

    monkeypatch.setattr(rt, "arxiv", source)
    logs = []
    r = rt.Retriever(tmp_path, lambda _: None, logs.append)
    for damage in ("{", "null", '{"rows": [],"count":-1,"total":1}'):
        assert list(r.feed("demo", "", "", 1))[0]["id"] == "2612.00020"
        next(tmp_path.glob("*.json")).write_text(damage, encoding="utf8")
    assert list(r.feed("demo", "", "", 1))
    assert len(calls) == 4 and len(logs) == 3


def test_openalex_pagination_cycle(tmp_path, monkeypatch):
    log = []

    def fetch(path, **opts):
        return {
            "results": [{}],
            "meta": {"count": 5000, "next_cursor": {"*": "a", "a": "b", "b": "a"}[opts["cursor"]]},
        }

    monkeypatch.setattr(rt, "openalex", fetch)
    monkeypatch.setattr(rt, "alex_paper", lambda x: sample(20))
    r = rt.Retriever(tmp_path, lambda _: None, log.append)
    assert len(list(r.indexed("", 0))) == 3
    assert "重复" in log[0]


def test_report_corruption_does_not_trap_ui(tmp_path):
    s = wb.Workbench(tmp_path, lambda: [sample(20)], list)
    result = run(s)
    assert result["status"] == "completed"
    assert result["stats"]["quality"]["current"]["total"] == 1
    path = tmp_path / result["id"] / "report.json"
    path.write_text("{}", encoding="utf8")
    assert s.get(result["id"])["status"] == "failed"
    assert s.listing()["runs"][0]["status"] == "failed"
    assert run(s)["status"] == "completed"


def test_terminal_write_failure_releases_slot(tmp_path, monkeypatch):
    s = wb.Workbench(tmp_path, lambda: [sample(20)], list)
    save = s.save

    def flaky(row):
        if "finished" in row and not getattr(flaky, "failed", False):
            flaky.failed = True
            raise sqlite3.OperationalError("storage busy")
        save(row)

    monkeypatch.setattr(s, "save", flaky)
    assert run(s)["status"] == "completed" and flaky.failed
    assert run(s)["status"] == "completed" and s.unsaved is None


def test_no_disk_does_not_claim_success(tmp_path, monkeypatch):
    s = wb.Workbench(tmp_path, lambda: [sample(20)], list)

    def full(*_):
        raise OSError("No free space")

    monkeypatch.setattr(wb, "write_json", full)
    r = run(s)
    assert r["status"] == "failed" and "已保存" not in r["progress"][-1]
    assert any("磁盘空间" in msg for msg in r["warnings"])


def test_sign_inversion():
    assert not _grounded("变化 +5%", "Change −5%")
    assert _grounded("变化 -5％", "Change −5%")


def test_report_preserves_exponents_and_rejects_hidden_links():
    original = "Loss 3e-7, speedup 8×"
    assert _grounded("损失为 3e-7，加速 8×", original)
    for bad in ["损失为 3", "加速 8%", "原文 https：//fake", "引文\u202e伪造"]:
        assert not _grounded(bad, original)


def test_failed_run_excluded_from_library(monkeypatch):
    from paper_triage import webapp as web

    rows = [{"kind": k, "id": k} for k in ("failed", "ok", "fallback", "legacy")]
    monkeypatch.setattr(web, "history", lambda: rows)
    monkeypatch.setattr(web, "task", lambda rid: (rid, None))
    monkeypatch.setattr(web, "papers", lambda rid, _: [{"id": rid}])
    assert [p["id"] for p in web.legacy_library()] == ["ok", "fallback", "legacy"]


def test_local_retry_keeps_model_off(tmp_path, monkeypatch):
    s = wb.Workbench(tmp_path, lambda: [sample(20)], list)
    previous = run(s)
    calls = []
    monkeypatch.setattr(wb, "ModelSession", lambda *_: calls.append(1))
    with pytest.raises(ValueError):
        s.command("retry", {"id": previous["id"], "ai": "false"})
    rid = s.command("retry", {"id": previous["id"], "ai": True})["id"]
    deadline = time.monotonic() + 6
    while s.active and time.monotonic() < deadline:
        time.sleep(0.02)
    state = s.get(rid)
    assert state["status"] == "completed" and not calls and state["ai"] is False
