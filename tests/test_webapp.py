import json
import threading
import urllib.error
import urllib.request

import pytest

from paper_triage import webapp as web


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "BOOKMARKS", tmp_path / "bookmarks.json")
    monkeypatch.setattr(web, "JOB", {})
    srv = web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:" + str(srv.server_port) + "/api/"
    finally:
        srv.shutdown()
        srv.server_close()


def test_web_post_requires_session_and_same_origin(server):
    def post(headers):
        request = urllib.request.Request(
            server + "bookmark", data=b'{"id":"2612.12345","saved":true}', headers=headers
        )
        with urllib.request.urlopen(request, timeout=4) as response:
            return json.load(response)

    for headers in ({}, {"X-Paper-Token": web.TOKEN, "Origin": "https://example.org"}):
        with pytest.raises(urllib.error.HTTPError) as err:
            post(headers)
        assert err.value.code == 403
    assert post({"X-Paper-Token": web.TOKEN}) == {"saved": ["2612.12345"]}


def test_web_does_not_apply_stale_proposal(monkeypatch):
    monkeypatch.setattr(web, "JOB", {})
    monkeypatch.setattr(
        web, "task", lambda rid: (None, dict(status="awaiting_approval", proposal_id="current"))
    )
    with pytest.raises(ValueError, match="修复方案已变化"):
        web.command("approve", {"id": "x", "proposal": "old"})
    assert not web.JOB


def test_web_accepts_only_valid_collection_limits(monkeypatch):
    monkeypatch.setattr(web, "JOB", {})
    for body in [{"limit": 5000}, {"days": 0}, {"limit": True}]:
        with pytest.raises(ValueError):
            web.command("start", body)
    assert not web.JOB


def test_web_failed_run_cannot_escape_output(tmp_path):
    with pytest.raises(ValueError):
        web.output_dir(tmp_path, {"collection": {"output": "../../.env"}})


def test_web_rejects_parallel_job(monkeypatch):
    monkeypatch.setattr(web, "JOB", {"running": True})
    with pytest.raises(ValueError, match="正在执行|在执行"):
        web.command("start", {})
