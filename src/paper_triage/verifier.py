"""Fixed evaluator, mounted read-only outside the agent workspace in Docker."""

import importlib.util
import json
from datetime import datetime


def run(path="/work/collector.py"):
    results = []
    try:
        spec = importlib.util.spec_from_file_location("candidate", path)
        candidate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(candidate)
    except Exception as exc:
        return {"passed": False, "tests": [{"name": "import", "passed": False, "error": str(exc)[:500]}]}

    def paper(id="2612.00321v1", title="Alpha", date="2026-12-01"):
        return {"id": id, "title": title, "published": date}

    def feed(pages):
        return lambda page: pages[page] if page < len(pages) else []

    def pagination():
        calls = []
        pages = [[paper("2612.00321")], [paper("2612.00322")], []]

        def fetch(page):
            calls.append(page)
            return pages[page]

        out = candidate.collect(fetch, "2026-12-01")
        assert [p["id"] for p in out] == ["2612.00321", "2612.00322"], "第二页记录缺失"
        assert calls == [0, 1, 2], "应逐页访问，遇空页结束"

    def deduplication():
        rows = [
            paper("https://arxiv.org/abs/2612.00321v1"),
            paper("2612.00321v2", " New title ", "2026-12-02"),
        ]
        out = candidate.collect(feed([rows]), "2026-12-01")
        assert len(out) == 1 and out[0]["id"] == "2612.00321" and out[0]["title"] == "New title", (
            "ID 归一化/保留最新版本错误"
        )

    def timezone_case():
        rows = [
            paper("2612.00321", date="2026-12-01T00:15:00+08:00"),
            paper("2612.00322", date="2026-12-01T00:00:00Z"),
        ]
        out = candidate.collect(feed([rows]), "2026-12-01")
        assert [p["id"] for p in out] == ["2612.00322"], "必须换算 UTC 后判断边界"
        assert datetime.fromisoformat(out[0]["published"]).utcoffset().total_seconds() == 0

    def retry():
        calls = []

        def fetch(page):
            calls.append(page)
            if page == 0 and calls.count(0) < 3:
                raise TimeoutError("simulated transient timeout")
            return [paper()] if page == 0 else []

        out = candidate.collect(fetch, "2026-12-01")
        assert len(out) == 1 and calls.count(0) == 3, "短暂超时应有界重试"

    def exhausted():
        calls = []

        def fetch(page):
            calls.append(page)
            raise TimeoutError("persistent failure")

        try:
            candidate.collect(fetch, "2026-12-01")
        except TimeoutError:
            assert len(calls) == 3, "永久超时必须恰好三次后报错"
        else:
            raise AssertionError("永久超时不能伪装为空结果")

    def invalid_rows():
        rows = [
            {"id": "2612.00320", "published": "2026-12-01"},
            paper(title=" "),
            paper(date="bad-date"),
            paper(),
        ]
        out = candidate.collect(feed([rows]), "2026-12-01")
        assert len(out) == 1 and out[0]["title"] == "Alpha", "坏记录应跳过，正常记录保留"

    def boundaries():
        calls = []

        def fetch(page):
            calls.append(page)
            return [paper(f"2612.{page + 400:05}")]

        out = candidate.collect(fetch, "2026-12-01", max_pages=2)
        assert len(out) == 2 and calls == [0, 1], "max_pages 边界错误"
        assert candidate.collect(fetch, "2026-12-01", max_pages=0) == []

    def ordering():
        rows = [paper("2612.00325"), paper("2612.00324"), paper("2612.00323", date="2026-11-30")]
        before = json.dumps(rows)
        out = candidate.collect(feed([rows]), "2026-12-01")
        assert [p["id"] for p in out] == ["2612.00324", "2612.00325"], "过滤或稳定排序错误"
        assert json.dumps(rows) == before, "不能修改输入对象"

    for test in [
        pagination,
        deduplication,
        timezone_case,
        retry,
        exhausted,
        invalid_rows,
        boundaries,
        ordering,
    ]:
        try:
            test()
            results.append({"name": test.__name__, "passed": True})
        except Exception as exc:
            results.append(
                {"name": test.__name__, "passed": False, "error": f"{type(exc).__name__}: {exc}"[:600]}
            )
    return {
        "passed": all(t["passed"] for t in results),
        "passed_count": sum(t["passed"] for t in results),
        "total": len(results),
        "tests": results,
    }


if __name__ == "__main__":
    print("PAPER_TRIAGE_RESULT=" + json.dumps(run(), ensure_ascii=False))
