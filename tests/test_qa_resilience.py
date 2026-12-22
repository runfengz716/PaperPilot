"""Offline acceptance cases. No production files, network, model or timing assertions."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import perf_counter
from types import SimpleNamespace

import pytest

from paper_triage.qa import GroundedQA, _check, _scope


def _paper(i, abstract):
    pid = f"2501.{i:05}"
    return {
        "id": pid,
        "title": f"Study {i}",
        "abstract": abstract,
        "version": pid + "v2",
        "published": "2025-01-01",
    }


def _assistant(root, rows):
    def forbidden(*_):
        pytest.fail("Unexpected model call")

    return GroundedQA(SimpleNamespace(library=lambda: rows, root=root, saved=list), session=forbidden)


@pytest.fixture
def sample(tmp_path):
    texts = [
        "A multi-agent system with tool calling and memory.",
        "使用检索增强生成，分析大语言模型的幻觉。",
        "Benchmarking a single language agent.",
        "A graph neural network for regression.",
    ]
    return _assistant(tmp_path, [_paper(i, t) for i, t in enumerate(texts)])


@pytest.mark.parametrize(
    ("question", "wanted"),
    [
        ("多智能体", [0]),
        ("工具调用", [0]),
        ("agent memory", [0]),
        ("Retrieval-augmented generation", [1]),
        ("LLM hallucinations", [1]),
        ("图神经网络", [3]),
        ("arXiv:2501.00001v2", [1]),
        ("2501.00001v1", []),
        ("RAG 工具调用", []),
        ("具身智能", []),
        ("2501.99999", []),
        ("Multi-agent RAG", []),
    ],
)
def test_bilingual_exact_hits(sample, question, wanted):
    result = sample.query({"question": question, "ai": not wanted})
    assert [h["id"] for h in result["hits"]] == [f"2501.{i:05}" for i in wanted]


def test_revision_and_detail_selection_match(tmp_path):
    newer = _paper(0, "Significant progress on agent memory.")
    older = dict(_paper(0, "Now obsolete."), version="2501.00000v1")
    qa = _assistant(tmp_path, [newer, older])
    result = qa.query({"question": "智能体记忆"})
    assert result["hits"][0]["paper"] == newer
    qa = _assistant(tmp_path, [dict(newer, id=newer["version"])])
    assert qa.query({"question": "智能体"})["hits"][0]["paper"]["id"] == newer["id"]


def test_no_cross_topic_fallback(sample):
    ids = ["2501.00000", "2501.00001"]
    context = {"previous": "研究方向", "previousIds": ids}
    for q in ("2501.00002", "这些论文中有强化学习研究吗", "第一篇讨论了RAG吗"):
        assert not sample.query({"question": q, "ai": True, **context})["hits"]
    result = sample.query({"question": "哪些支持工具调用", **context})
    assert [h["id"] for h in result["hits"]] == ids[:1]


def test_ranges_and_lists():
    ids = [f"2501.{i:05}" for i in range(12)]
    for q in ("比较第1和第2篇", "第１、２篇", "[1] 和 ［2］", "第一篇和第二篇"):
        assert _scope(q, "讨论", ids) == ids[:2]
    assert _scope("第九至第十二篇", "讨论", ids) == ids[8:]
    with pytest.raises(ValueError):
        _scope("第十三篇", "讨论", ids)


@pytest.mark.parametrize(
    "text", ["变化为5%", "变化为＋5％", "损失为3", "参考 https：//fake", "答案\u202e伪造"]
)
def test_number_sign_exponent_and_control_characters(text):
    quote = "The change was −5 % and the loss was 3e-7."

    def check(value):
        return _check({"claims": [{"ref": 1, "quote": quote, "text": value}]}, {1: {"snippet": quote}})

    assert check(text) == ({}, True)
    assert check("变化为-5%，损失为3e-7")[0]


def test_busy_model_keeps_local_access(sample):
    ready, finish = Event(), Event()

    def block(*_, **kw):
        ready.set()
        assert finish.wait(10)
        return {"claims": []}

    sample.session = lambda *_: block
    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(sample.query, {"question": "多智能体", "ai": True})
        try:
            assert ready.wait(10)
            assert "正在生成" in sample.query({"question": "工具调用", "ai": True})["warning"]
            assert sample.query({"question": "图神经网络"})["hits"][0]["id"] == "2501.00003"
        finally:
            finish.set()
        assert future.result()["warning"]


def test_parallel_snapshot_search(tmp_path):
    rows = [
        _paper(
            i,
            "Multi-agent planning in changing environments. " * 23
            + (" RAG" if i % 100 == 0 else " tool use"),
        )
        for i in range(2000)
    ]
    qa = _assistant(tmp_path, rows)
    start = perf_counter()
    stats = qa.refresh()
    indexed = perf_counter()
    assert (stats["papers"], stats["chunks"]) == (2000, 4000)

    def read(i):
        r = qa.query({"question": ["多智能体", "2501.00000", "RAG"][i % 3]})
        assert r["stats"]["updated"] == 0
        return len(r["hits"])

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(read, range(12))) == [8, 1, 8] * 4
    print(
        f"2000 papers, indexed {indexed - start:.3f}s, 12 searches (4 workers): {perf_counter() - indexed:.3f}s"
    )
