import time
from datetime import date

import pytest

from paper_triage import retrieval as rt
from paper_triage.dispatcher import plan_request
from paper_triage.feeds import SITES, get_ids, match_site
from paper_triage.network import Network
from paper_triage.workbench import Workbench, export


def plan(q, prev=None, **opts):
    return plan_request(dict(question=q, **opts), prev or {}, None, print, date(2026, 12, 13))


def paper(i):
    return dict(
        id=f"2612.{i:05}",
        title="Agent memory",
        authors=["A B", "C D"],
        categories=["cs.LG"],
        published="2026-12-11",
        abstract="We introduce a benchmark to evaluate agent memory. Performance is mixed. " * 2,
        updated="",
        url="https://arxiv.org/abs/" + f"2612.{i:05}",
    )


def test_time_and_ids():
    p = plan("最近7天机器学习有哪些方向")
    assert (p["start"], p["baseline_start"], p["categories"]) == ("2026-12-07", "2026-11-30", ["cs.LG"])
    assert rt.date_query(p["start"], p["end"]) == "submittedDate:[202612061600 TO 202612131559]"
    q = plan("精读 arXiv 2612.11111", source="library")
    assert not q["entity"] and q["ids"] == ["2612.11111"] and q["mode"] == "paper"
    q = plan("展开第2个方向", {"result": {"topics": [{}, dict(name="Agent", ids=["2612.12345"])]}})
    assert q["source"] == "previous" and q["ids"] == ["2612.12345"]
    with pytest.raises(ValueError):
        plan("test", limit=-1)


def test_pagination_and_checkpoint(tmp_path, monkeypatch):
    calls = []

    def mock(params):
        calls.append(params["start"])
        return dict(
            rows=[paper(i) for i in range(1 + params["start"], 3 + params["start"])], total=4, count=2
        )

    monkeypatch.setattr(rt, "arxiv", mock)
    r = rt.Retriever(tmp_path, print, print)
    p = plan("机器学习日报", limit=0)
    assert len(r.collect(p, [])) == 4
    assert len(r.collect(p, [])) == 4
    assert calls == [0, 2]


def test_seed_reconcile_and_graph(tmp_path):
    n = Network(tmp_path / "sources.db")
    body = {"csv": "name,组织/机构/单位,研究方向\nA B,ABC,Agent\nW W,XYZ,Vision\n"}
    info = n.action(dict(body, action="preview"))
    assert info["preview"]["added"] == 2 and not n.overview()["total"]
    with pytest.raises(ValueError):
        n.action(dict(body, action="import", digest="wrong"))
    n.action(dict(body, action="import", digest=info["preview"]["digest"]))
    assert n.discover([paper(1), paper(2)])["added"] == 1
    assert n.discover([paper(1)])["added"] == 0
    assert n.overview()["edges"][0]["weight"] == 2
    assert n.overview()["stats"]["coverage"] == 100
    first = n.resolve("A B")[0]["id"]
    second = n.resolve("C D")[0]["id"]
    n.action({"action": "edit", "id": first, "aliases": ["AB"]})
    n.action(dict(body, action="import"))
    assert n.resolve("AB")[0]["id"] == first
    n.action({"action": "merge", "id": second, "target": first})
    assert n.resolve("C D")[0]["id"] == first
    n.action({"action": "undo", "id": first})
    assert n.resolve("C D")[0]["id"] == second
    n.action({"action": "follow", "id": first})
    assert n.follows()[0]["name"] == "A B"


def test_affiliation_is_paper_specific():
    person = plan("A B 的全部论文", kind="author", entity="A B")
    assert rt.classify(paper(1), person) is False
    assert rt.classify(dict(paper(1), bylines=[dict(id="A55")]), dict(person, oid="A55")) is True
    org = plan("实验室论文", kind="lab", entity="Sample Lab")
    assert rt.classify(paper(2), dict(org, members=["a b"])) is False
    assert rt.classify(dict(paper(2), affiliations=["Sample Laboratory"]), org) is False
    assert rt.classify(dict(paper(2), affiliations=["Sample Lab"]), org) is True
    assert rt.classify(paper(3), org) is None
    assert match_site("TSAIL") == "tsail"
    assert rt.classify(dict(paper(3), collection_page=SITES["tsail"][1][0]), dict(org, entity="TSAIL"))
    assert get_ids("https://arxiv.org/abs/2612.17231v2 and 2612.17231") == ["2612.17231"]


def run(s, **kw):
    rid = s.command("research", dict(kw, ai=False))["id"]
    deadline = time.monotonic() + 5
    while s.active and time.monotonic() < deadline:
        time.sleep(0.03)
    r = s.get(rid)
    assert r["status"] == "completed", r
    return r


def test_offline_confirmation_history_exports(tmp_path):
    s = Workbench(tmp_path, lambda: [paper(5)], lambda: [])
    q = dict(question="研究 A B 的成果", source="library", mode="profile", entity="A B", kind="author")
    r = run(s, **q)
    assert r["stats"]["pending"] == 1 and not r["result"]["cards"]
    s.network_action(
        dict(action="verify", id=r["id"], paper=paper(5)["id"], decision="confirm", evidence="公开出版物列表")
    )
    x = run(s, **q)
    assert x["stats"]["current"] == 1 and s.get(r["id"])["stats"]["pending"] == 1
    follow = run(s, **dict(question="精读第一篇", parent=x["id"]))
    assert follow["stats"]["current"] == 1
    assert b"2612.00005" in export(follow, "csv") and b"arxiv.org/abs/" in export(follow, "md")
    assert s.monitor()["enabled"] is False


def test_cancel_does_not_mutate_snapshot(tmp_path, monkeypatch):
    def fake(self, plan, local):
        for i in range(100):
            self.progress(str(i))
            time.sleep(0.02)

    monkeypatch.setattr(rt.Retriever, "collect", fake)
    s = Workbench(tmp_path, lambda: [], lambda: [])
    resp = s.command("research", dict(question="AI", ai=False))
    s.command("cancel", resp)
    for _ in range(100):
        if not s.active:
            break
        time.sleep(0.02)
    assert s.get(resp["id"])["status"] == "cancelled"


def test_scheduled_sync_and_revisions(tmp_path, monkeypatch):
    s = Workbench(tmp_path, lambda: [], lambda: [])
    calls = []

    def mock(params):
        calls.append(params["sortBy"])
        p = dict(
            paper(7), published=str(rt.datetime.now(rt.CN).date()), updated=str(rt.datetime.now(rt.CN).date())
        )
        return dict(rows=[p], total=1, count=1)

    monkeypatch.setattr(rt, "arxiv", mock)
    s.tick()
    assert not calls
    s.monitor(dict(enabled=True, days=1, topic="机器学习"))
    s.tick()
    s.tick()
    assert calls == ["submittedDate", "lastUpdatedDate"]
    assert len(s.library()) == 1 and s.monitor().get("success")


def test_offline_review_batch(tmp_path):
    s = Workbench(tmp_path, lambda: [paper(7), paper(8)], lambda: [])
    q = dict(question="A B 的研究方向", source="library", entity="A B", kind="author")
    r = run(s, **q)
    s.network_action(
        dict(action="review_batch", id=r["id"], papers=["2612.00007", "2612.00008"], evidence="官网")
    )
    assert run(s, **q)["stats"]["current"] == 2
    s.network_action(dict(action="verify", id=r["id"], paper="2612.00008", decision="exclude"))
    assert run(s, **q)["stats"]["current"] == 1


def test_anonymous_limit_does_not_promote_names(tmp_path, monkeypatch):
    def mock(*args, **kwargs):
        raise RuntimeError("OpenAlex 请求失败（429）")

    monkeypatch.setattr(rt, "openalex", mock)
    monkeypatch.setattr(rt, "arxiv", lambda params: dict(rows=[paper(1)], total=1, count=1))
    s = Workbench(tmp_path, lambda: [], lambda: [])
    r = run(s, question="A B 的全部论文", entity="A B", kind="author")
    assert r["stats"]["pending"] == 1
    assert r["result"]["ranking"] == []
    assert any("429" in msg for msg in r["warnings"])


def test_bookmark_updates_recommendations(tmp_path):
    n = Network(tmp_path / "n.db")
    n.discover([paper(1)])
    n.bookmark("2612.00001", True)
    assert n.overview(status="recommended")["total"] == 2
    n.bookmark("2612.00001", False)
    assert not n.overview(status="recommended")["total"]
