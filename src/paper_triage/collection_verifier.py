"""Independent offline contract checks for the real collector; container-mounted read-only."""

import importlib.util
import json
import tempfile
from pathlib import Path


def feed(entries, total=None):
    total = len(entries) if total is None else total
    return (
        '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:o="http://a9.com/-/spec/opensearch/1.1/">'
        f"<o:totalResults>{total}</o:totalResults>" + "".join(entries) + "</feed>"
    ).encode()


def entry(identifier="2612.12345v1", title="A paper", date="2026-12-10T00:00:00Z"):
    return f'<entry><id>http://arxiv.org/abs/{identifier}</id><title>{title}</title><summary>Abstract</summary><published>{date}</published><updated>{date}</updated><author><name>A Author</name></author><category term="cs.AI"/></entry>'


def run(path="/work/collector.py"):
    spec = importlib.util.spec_from_file_location("candidate", path)
    candidate = importlib.util.module_from_spec(spec)
    results = []
    try:
        spec.loader.exec_module(candidate)
        config = {
            "categories": ["cs.AI"],
            "start_date": "2026-12-09",
            "end_date": "2026-12-12",
            "max_results": 5,
        }

        def parse():
            rows, total, invalid, count = candidate.parse_feed(feed([entry()]))
            assert total == count == 1 and invalid == 0 and rows[0]["id"] == "2612.12345"
            assert rows[0]["authors"] == ["A Author"] and rows[0]["url"].startswith("https://arxiv.org/abs/")

        def invalid():
            rows, _, bad, _ = candidate.parse_feed(feed([entry(title=""), entry(date="bad"), entry()]))
            assert len(rows) == 1 and bad == 2

        def response_error():
            try:
                candidate.parse_feed(b"<html>service unavailable</html>")
            except ValueError:
                return
            raise AssertionError("HTML 错误页不能解析为成功空结果")

        def pagination():
            calls = []

            def fetch(url, page):
                calls.append(page)
                return feed([entry(f"2612.1234{page}v1")], 2)

            with tempfile.TemporaryDirectory() as d:
                rows = candidate.collect(config, Path(d), fetch=fetch, pause=lambda _: None)
                assert len(rows) == 2 and calls == [0, 1]
                assert len(json.loads((Path(d) / "papers.json").read_text())) == 2
                assert (Path(d) / "papers.csv").exists()

        def dedup_date_limit():
            with tempfile.TemporaryDirectory() as d:
                data = feed(
                    [entry(), entry("2612.12345v2"), entry("2612.12346", date="2026-11-01T00:00:00Z")]
                )
                rows = candidate.collect(config, Path(d), fetch=lambda *_: data, pause=lambda _: None)
                assert len(rows) == 1
            with tempfile.TemporaryDirectory() as d:
                cfg = dict(config, max_results=1)
                rows = candidate.collect(
                    cfg, Path(d), fetch=lambda *_: feed([entry(), entry("2612.12346")]), pause=lambda _: None
                )
                assert len(rows) == 1

        def failure_is_not_success():
            def fail(*_):
                raise TimeoutError("fixture")

            with tempfile.TemporaryDirectory() as d:
                try:
                    candidate.collect(config, Path(d), fetch=fail, pause=lambda _: None)
                except TimeoutError:
                    assert (Path(d) / "metrics.json").exists()
                    return
                raise AssertionError("网络失败不能吞掉并标记正常")

        for test in [parse, invalid, response_error, pagination, dedup_date_limit, failure_is_not_success]:
            try:
                test()
                results.append({"name": test.__name__, "passed": True})
            except Exception as exc:
                results.append({"name": test.__name__, "passed": False, "error": str(exc)[:300]})
    except Exception as exc:
        results.append({"name": "import", "passed": False, "error": str(exc)[:300]})
    return {
        "passed": len(results) == 6 and all(t["passed"] for t in results),
        "total": 6,
        "passed_count": sum(t["passed"] for t in results),
        "tests": results,
    }


if __name__ == "__main__":
    print("PAPER_TRIAGE_RESULT=" + json.dumps(run(), ensure_ascii=False))
