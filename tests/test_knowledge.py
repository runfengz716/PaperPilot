import json
from datetime import datetime

import pytest

from paper_triage.knowledge import Knowledge
from paper_triage.retrieval import CN
from paper_triage.storage import digest


def paper(pid="2501.12345", **extra):
    return {
        "id": pid,
        "title": "Tool use in multi-agent systems",
        "abstract": "We measure hallucinations in large language models.",
        "authors": ["Alice Smith", "王海燕"],
        "published": datetime.now(CN).date().isoformat(),
        "updated": "2025-01-01",
        "version": pid + "v1",
        **extra,
    }


def cache(root, p, content):
    key = digest("https://arxiv.org/abs/" + p["version"] + str(p["updated"]) + str(p["version"]))
    path = root / "cards" / "pages" / (key + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(["excerpt", {"第11页": content}]), encoding="utf-8")
    return path


def test_incremental_index_persists_and_uses_exact_revision(tmp_path):
    kb = Knowledge(tmp_path)
    p = paper()
    assert kb.stats()["papers"] == 0
    assert kb.sync([p, p]) == {"papers": 1, "chunks": 1, "pdfPapers": 0, "updated": 1, "removed": 0}
    assert Knowledge(tmp_path).search("幻觉")[0]["snippet"] == p["abstract"]
    assert kb.sync([p])["updated"] == 0
    text = ("many words " * 150) + "Retrieval-augmented generation is used here. " + ("many words " * 100)
    cache(tmp_path, p, text)
    assert kb.sync([p])["pdfPapers"] == 1
    assert kb.stats()["chunks"] > 2
    hits = kb.search("检索增强生成", kind="pdf")
    assert len(hits) == 1
    h = hits[0]
    assert h["page"] == 11 and h["source"] == "pdf" and h["matched"] == ["rag"]
    assert "Retrieval-augmented" in h["snippet"] and h["snippet"] in text and len(h["snippet"]) <= 900
    assert not kb.search("RAG", kind="abstract")
    assert kb.sync([p])["updated"] == 0

    new = paper(version=p["id"] + "v2", abstract="New results on diffusion.")
    stats = kb.sync([new, p])
    assert stats["updated"] == 1 and stats["pdfPapers"] == 0
    assert not kb.search("RAG") and not kb.search("幻觉")
    assert kb.search("扩散模型")[0]["url"].endswith("v2")
    path = cache(tmp_path, new, "A new paper on robot motion.")
    assert kb.sync([new])["pdfPapers"] == 1
    assert kb.search("机器人", kind="pdf")
    path.write_text("incomplete", encoding="utf-8")
    assert kb.sync([new])["pdfPapers"] == 0
    assert not kb.search("机器人")
    assert kb.sync([])["removed"] == 1
    assert not kb.search("扩散模型")


def test_filters_and_precision(tmp_path):
    kb = Knowledge(tmp_path)
    p = paper()
    old = paper(
        "2401.23456",
        title="An agent",
        abstract="Evaluating LLMs.",
        published="2024-01-01",
        authors=["Bob Jones"],
    )
    empty = paper("2401.56789", title="机器学习", abstract="", authors=["Chris Brown"])
    kb.sync([p, old, empty])
    assert kb.search("多 智 能 体，工具调用")[0]["id"] == p["id"]
    assert len(kb.search("多智能体")) == 1
    assert len(kb.search("智能体")) == 2
    assert len(kb.search("智能体", days=1)) == 1
    assert kb.search("智能体", saved={old["id"]})[0]["id"] == old["id"]
    assert not kb.search("智能体", saved=set())
    assert not kb.search("智能体", kind="pdf")
    assert kb.search("machine learning")[0]["source"] == "title"
    assert not kb.search("机器学习", kind="abstract")
    assert kb.search("请总结大语言模型的幻觉研究进展", limit=1)[0]["id"] == p["id"]
    assert kb.search("Alice Smith")[0]["authors"] == p["authors"]
    assert kb.search("王海燕")[0]["id"] == p["id"]
    assert kb.search("https://arxiv.org/pdf/2401.23456v1.pdf")[0]["id"] == old["id"]
    assert not kb.search("arXiv:9901.98765")
    assert not kb.search("nonexistent OR * : '  [] ")
    assert not kb.search("最近7天有哪些论文？")
    assert not kb.search("")
    with pytest.raises(ValueError):
        kb.search("LLM", kind="unknown")
    assert kb.sync([p, empty])["removed"] == 1
    assert not kb.search("Bob")
    assert kb.search("机器学习")
    assert kb.search("Alice Smith")


def test_generic_qualifiers_do_not_replace_the_subject(tmp_path, monkeypatch):
    kb = Knowledge(tmp_path)
    irrelevant = paper(title="Agent evaluation", abstract="Evaluation of a single autonomous agent.")
    kb.sync([irrelevant])
    assert not kb.search("多智能体")
    assert not kb.search("RAG 评测")
    assert not kb.search("智能体记忆")
    assert not kb.search("AI Agent 如何评估工具调用的可靠性？")
    assert not kb.search("RAG 如何减少智能体幻觉")
    assert kb.search("智能体或 RAG")
    assert kb.search("评测")
    relevant = paper("2501.00001", title="Evaluation of retrieval augmented generation")
    kb.sync([irrelevant, relevant])
    assert [h["id"] for h in kb.search("RAG 评测")] == [relevant["id"]]
    monkeypatch.setattr("paper_triage.knowledge._INDEX_VERSION", 999)
    assert kb.sync([irrelevant, relevant])["updated"] == 2
    assert kb.sync([irrelevant, relevant])["updated"] == 0
