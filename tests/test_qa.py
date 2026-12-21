from types import SimpleNamespace

import pytest

from paper_triage.qa import GroundedQA, _check

TEXT = "We evaluate multi-agent collaboration in an open environment."
PAPER = {
    "id": "2601.12000",
    "title": "Multi-agent collaboration",
    "published": "2026-01-01",
    "abstract": TEXT,
    "private": "do not share",
}


@pytest.fixture
def qa(tmp_path):
    workbench = SimpleNamespace(root=tmp_path, library=lambda: [PAPER], saved=list)
    return GroundedQA(workbench, session=lambda *_: pytest.fail("unexpected model call"))


def test_follow_up_uses_only_selected_paper(qa):
    other = dict(PAPER, id="2601.12345")
    qa.workbench.library = lambda: [PAPER, other]
    previous = {"previous": "多智能体", "previousIds": [other["id"], PAPER["id"]]}
    for q in ("第二篇的研究局限？", "第 2 篇使用了什么工具", "总结 [2]"):
        result = qa.query({"question": q, **previous})
        assert [h["id"] for h in result["hits"]] == [PAPER["id"]]
    assert not qa.query({"question": "第二篇", "saved": True, **previous})["hits"]
    with pytest.raises(ValueError, match="上轮只有"):
        qa.query({"question": "第3篇", **previous})


@pytest.mark.parametrize(
    "option",
    [
        {"ai": "false"},
        {"saved": 1},
        {"days": True},
        {"days": 8},
        {"limit": 0},
        {"limit": 99},
        {"kind": "raw"},
        {"previous": None},
        {"question": " "},
        {"question": "a" * 501},
    ],
)
def test_validate(qa, option):
    with pytest.raises(ValueError):
        qa.query({"question": "agent", **option})


def test_default_local_and_empty(qa):
    assert qa.refresh()["papers"] == 1
    assert qa.refresh()["updated"] == 0
    assert qa.query({"question": "多智能体"})["hits"][0]["paper"] == PAPER
    for filters in ({"saved": True}, {"kind": "pdf"}, {"question": "zzzzz"}):
        result = qa.query({"question": "agent", "ai": True, **filters})
        assert not result["hits"] and not result["answer"] and result["warning"]
    qa.workbench.library = lambda: [dict(PAPER, abstract="")]
    assert qa.query({"question": "agent", "ai": True})["warning"]


def test_model_refs_and_minimized_context(qa):
    def model(stats, progress):
        def ask(role, instructions, payload, **options):
            stats["tokens"] += 90
            assert "private" not in str(payload)
            assert options["max_retries"] == 0
            assert payload["previous"] == "多智能体"
            assert payload["evidence"][0]["snippet"] == TEXT
            return {
                "claims": [
                    {"text": "有 99% 成功率", "ref": 1, "quote": TEXT},
                    {"text": "研究了多智能体协作。", "ref": 1, "quote": TEXT},
                ]
            }

        return ask

    qa.session = model
    result = qa.query({"question": "用了什么环境", "previous": "多智能体", "ai": True})
    assert result["answer"] == "研究了多智能体协作。 [1]"
    assert result["warning"] and result["tokens"] == 90
    assert result["hits"][0]["quote"] == TEXT


def test_bad_quotes_and_model_failure(qa):
    variants = [
        {"ref": 0},
        {"ref": True},
        {"ref": 2},
        {"quote": "X" + TEXT},
        {"quote": "short"},
        {"text": "研究成果[2]"},
        {"text": "研究成果 https://invalid"},
        {"text": "效率 ９５％"},
    ]
    rows = [{"text": "研究结果", "ref": 1, "quote": TEXT, **bad} for bad in variants]
    assert _check({"claims": rows}, {1: {"snippet": TEXT}}) == ({}, True)

    def fail(*args, **kwargs):
        raise RuntimeError("secret")

    for model in (fail, lambda *_: fail, lambda *_: lambda *a, **kw: {"claims": rows}):
        qa.session = model
        result = qa.query({"question": "agent", "ai": True})
        assert result["warning"] and "secret" not in str(result)
        assert result["hits"] and result["method"] == "本地证据" and not result["answer"]
