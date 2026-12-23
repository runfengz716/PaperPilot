"""Contract tests with synthetic papers. No third-party requests are required."""

import pytest

from paper_triage import analysis_agents as aa
from paper_triage.dispatcher import plan_request
from paper_triage.knowledge import _pages


def sample(count=1):
    return [
        {
            "id": f"2609.{i:05d}",
            "title": f"Agent memory on task {i}",
            "published": "2026-01-01T00:00:00Z",
            "abstract": "We introduce a new benchmark for evaluating agent memory. Results show mixed performance.",
            "authors": ["Data Author"],
            "affiliations": ["Research Institute"],
        }
        for i in range(count)
    ]


def ask(role, prompt, payload):
    assert "JSON" in prompt
    if role == "论文分析":
        return {
            "items": [
                {
                    "id": p["id"],
                    "headline": "智能体记忆的新评测",
                    "summary": "作者构造了记忆评测，模型表现不一。",
                    "method": "基准比较",
                    "result": "表现不一",
                    "limitation": "未提供基线",
                    "quote": "Results show mixed performance.",
                }
                for p in payload["papers"]
            ]
        }
    if role == "论文评审":
        return {
            "items": [
                {
                    "id": p["id"],
                    "scores": {"相关性": 5, "创新线索": 4, "证据": 3, "价值": 4, "复现": 1},
                    "reason": "作者提出了评测基准，未公开训练方法。",
                    "supported": True,
                }
                for p in payload["papers"]
            ]
        }
    assert role == "研究编辑"
    return {
        "sections": [
            {
                "heading": "发现",
                "text": "记忆能力仍有提升空间。",
                "ids": [p["id"] for p in payload["cards"][:2]],
            },
            {"heading": "单侧", "text": "只有一侧的结论", "ids": [payload["cards"][0]["id"]]},
            {"heading": "拒绝", "text": "未经核实的数字 95%", "ids": [payload["cards"][0]["id"]]},
            {"heading": "虚构", "text": "虚构的工作", "ids": ["9999.99999"]},
        ]
    }


def test_editor_keeps_numbers_local_to_one_quote(tmp_path):
    papers = sample(2)
    a, b = [p["id"] for p in papers]
    papers[0]["abstract"] = "Training split 80%. Accuracy reached 92% on the test set."

    def adversarial(role, prompt, payload):
        if role == "研究编辑":
            return {
                "sections": [
                    {"heading": "混用", "text": "另一项工作达到 92%", "ids": [a, b]},
                    {"heading": "误用", "text": "准确率 80%", "ids": [a]},
                    {"heading": "2026", "text": "从日期借用数字", "ids": [a]},
                    {"heading": "保留", "text": "测试集准确率 92%", "ids": [a, a]},
                ]
            }
        out = ask(role, prompt, payload)
        if role == "论文分析":
            next(row for row in out["items"] if row["id"] == a)["quote"] = (
                "Accuracy reached 92% on the test set."
            )
        return out

    report = aa.analyze({"mode": "trend"}, papers, adversarial, print, tmp_path)["markdown"]
    assert "测试集准确率 92%" in report
    assert not any(t in report for t in ("另一项工作达到", "准确率 80%", "从日期借用数字"))


def test_digest_ranking_cache_and_boundary(tmp_path):
    plan = {"mode": "digest", "topic": "智能体记忆", "budget": 12, "end": "2026-12-11"}
    papers = sample(17)
    result = aa.analyze(plan, papers, ask, print, tmp_path)
    assert sum(row["ai"] for row in result["ranking"]) == 12
    assert sum(row["selected"] for row in result["ranking"]) == 10
    assert result["ranking"][0]["score"] == 74
    assert result["markdown"].count("信号源　Research Institute") == 10
    assert "12.11【文字版】" in result["markdown"]
    assert "## 头条" in result["markdown"] and "## Agent" in result["markdown"]
    assert "### 4." not in result["markdown"].split("## Agent")[0]
    assert "2609.00010" not in result["markdown"]

    def no_call(*_):
        pytest.fail("reviews should have been cached")

    assert aa.analyze(plan, papers[::-1], no_call, print, tmp_path)["ranking"] == result["ranking"]


@pytest.mark.parametrize("mode", ["digest", "trend"])
def test_visible_numbers_resolve_to_the_same_paper(tmp_path, mode):
    import re

    papers = sample(10)
    for i, p in enumerate(papers):
        p["title"] = ("Agent " if i % 2 else "Robotics ") + str(i)
    result = aa.analyze({"mode": mode}, papers, None, print, tmp_path)
    body = result["markdown"].split("## 逐篇证据")[-1]
    matches = re.findall(
        r"### (\d+)\. [^\n]+\n+(?:信号源[^\n]+\n+链接　)?\[.*?\]\(https://arxiv.org/abs/([\d.]+)\)", body
    )
    assert sorted(int(i) for i, _ in matches) == list(range(1, 11 if mode == "digest" else 7))
    for i, pid in matches:
        plan = plan_request({"question": f"第{i}篇讲了什么"}, {"result": result}, None, print)
        assert plan["ids"] == [pid]


def test_long_legacy_excerpt_stays_searchable_but_model_input_is_bounded(tmp_path):
    paper = aa._normalise(sample())[0]
    key = aa.digest(paper["url"] + "NoneNone")
    path = tmp_path / "pages" / (key + ".json")
    content = "a" * 3000 + " legacy text"
    aa.write_json(path, ["excerpt", {"第3页": content}])
    assert _pages({key: path}, paper) == [(3, content)]
    assert aa._pdf(paper, tmp_path) == ("excerpt", {"第3页": content[:2100]})


def test_version_first_and_ambiguous_model_results(tmp_path):
    first = sample()[0]
    second = dict(first, version=first["id"] + "v2", updated="2026-01-01")
    first.update(version=first["id"] + "v1", updated="2026-02-01")
    assert aa._normalise([second, first])[0]["url"].endswith("v2")
    assert aa._index({"items": [first, second, sample(2)[1]]}) == {"2609.00001": sample(2)[1]}


@pytest.mark.parametrize(
    "bad",
    [
        ["full", {"摘要": "forged text"}],
        ["full", {"第1页": ""}],
        ["excerpt", {"第2页": 42}],
        ["unknown", {"第1页": "text"}],
        ["full", {"第2页": "missing first page"}],
        ["excerpt", {"第56页": "out of bounds"}],
    ],
)
def test_corrupt_cached_evidence_never_replaces_abstract(tmp_path, monkeypatch, bad):
    paper = aa._normalise(sample())[0]
    key = aa.digest(paper["url"] + "NoneNone")
    path = tmp_path / "pages" / (key + ".json")
    aa.write_json(path, bad)
    assert _pages({key: path}, paper) == []

    def unavailable(*args):
        raise OSError("offline")

    monkeypatch.setattr(aa.urllib.request, "build_opener", unavailable)
    monkeypatch.setattr(aa, "_pdf_last", 0)
    result = aa.analyze({"mode": "paper", "depth": "full"}, [paper], ask, print, tmp_path)
    assert result["cards"][0]["location"] == "摘要"
    assert result["cards"][0]["depth"] == "abstract"
    assert result["coverage"]["current"]["pdfRead"] == 0
    assert "forged text" not in result["markdown"]
    assert "正文未能读取" in result["markdown"]


def test_offline_dedup_and_links(tmp_path):
    papers = sample(3)
    papers[0]["version"] = "2609.00000v3"
    papers += [dict(papers[0], version="2609.00000v1", title="Old"), dict(papers[1], id="../../etc")]
    result = aa.analyze({"mode": "digest"}, papers, None, print, tmp_path)
    assert len(result["ranking"]) == 3
    assert "本地提取模式" in result["markdown"]
    assert result["markdown"].count("❤️ 认知提取") == 3
    assert "https://arxiv.org/abs/2609.00000v3" in result["markdown"]
    assert "Old" not in result["markdown"]


def test_trend_citations_and_baseline(tmp_path):
    papers = sample(4)
    papers[2]["window"] = "baseline"
    papers[3]["window"] = "baseline"
    result = aa.analyze({"mode": "trend", "budget": 2}, papers, ask, print, tmp_path)
    assert "记忆能力仍有提升空间" in result["markdown"]
    assert "只有一侧的结论" not in result["markdown"]
    assert result["coverage"]["baseline"]["verified"] == 1
    assert "未经核实" not in result["markdown"]
    assert "虚构" not in result["markdown"]
    assert "对照期 2 篇" in result["markdown"]
    assert len(result["ranking"]) == 2
    assert {c["window"] for c in result["cards"] if c["ai"]} == {"current", "baseline"}
    assert all(t["count"] == t["baseline"] == 2 for t in result["topics"])
    assert not aa.analyze({}, papers[2:], ask, print, tmp_path)["cards"]


def test_profile_timeline(tmp_path):
    papers = sample(2)
    papers[0]["published"] = "2023-12-31T20:10:00Z"
    result = aa.analyze({"mode": "profile", "entity": "Example Lab"}, papers, ask, print, tmp_path)
    assert "研究画像 · Example Lab" in result["markdown"]
    assert "- 2024 · 1 篇" in result["markdown"]
    assert "- 2026 · 1 篇" in result["markdown"]


def test_reject_bad_evidence(tmp_path):
    def broken(role, prompt, payload):
        result = ask(role, prompt, payload)
        if role == "论文分析":
            result["items"][0]["quote"] = "a phrase not in the input"
            result["items"][1]["summary"] = "虚构指标 38.6%"
        if role == "论文评审":
            result["items"][0]["scores"]["价值"] = 999
            result["items"][1]["supported"] = False
        return result

    r = aa.analyze({"mode": "digest"}, sample(5), broken, print, tmp_path)
    assert [item["id"] for item in r["ranking"] if item["selected"]] == ["2609.00004"]
    assert "虚构指标" not in r["markdown"]


def test_full_text_fallback(tmp_path, monkeypatch):
    def pdf(p, _cache):
        if p["id"].endswith("0"):
            raise OSError
        return "excerpt", {"第3页": "This is a verified experiment."}

    def read(role, prompt, payload):
        res = ask(role, prompt, payload)
        if role == "论文分析":
            res["items"][1]["quote"] = "This is a verified experiment."
        return res

    monkeypatch.setattr(aa, "_pdf", pdf)
    result = aa.analyze({"mode": "paper", "depth": "full"}, sample(2), read, print, tmp_path)
    assert result["cards"][0]["depth"] == "abstract"
    assert result["cards"][1]["location"] == "第3页"
    assert result["cards"][1]["depth"] == "excerpt"
    assert "正文未能读取" in result["markdown"]
    assert result["coverage"]["current"]["pdfCited"] == 1


def test_missing_verified_baseline_skips_comparison(tmp_path):
    def partial(role, prompt, payload):
        assert role != "研究编辑"
        if role == "论文分析":
            payload["papers"] = payload["papers"][:1]
        return ask(role, prompt, payload)

    papers = sample(2)
    papers[1]["window"] = "baseline"
    result = aa.analyze({"mode": "trend", "budget": 2}, papers, partial, print, tmp_path)
    assert "跨期比较仅采用主题计数" in result["markdown"]
    assert result["coverage"]["current"]["verified"] == 1
    assert result["coverage"]["baseline"]["planned"] == 1
    assert result["coverage"]["baseline"]["verified"] == 0


def test_preserve_partial_results_and_cancel(tmp_path):
    def cancel(message):
        if "评审" in message:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        aa.analyze({}, sample(4), ask, cancel, tmp_path)

    def fail(*_):
        raise RuntimeError("DeepSeek 余额不足. SECRET")

    result = aa.analyze({}, sample(), fail, print, tmp_path)
    assert "余额不足" in result["markdown"]
    assert "SECRET" not in result["markdown"]
    assert not result["cards"][0]["ai"]
