from fastapi.testclient import TestClient

from agentproof.plans import suite
from api import index
from proof import web
from release.files import FILES


def test_published_evidence(tmp_path, monkeypatch):
    client = TestClient(index.app)
    assert "89.17" in client.get("/").text
    assert "88.64" in client.get("/reputation").text
    monkeypatch.setattr(web, "ROOT", tmp_path)
    for path in (TestClient(web.app), client):
        for rid, archive in index.reports.items():
            assert (
                path.get("/r/" + rid + "/evidence.zip").content == archive.read_bytes()
            )
            assert path.get("/r/" + rid).status_code == 200
        assert "89.17" in path.get("/").text
    assert client.get("/browser").status_code == 404
    assert client.get("/r/" + index.record["id"] + "/signing.key").status_code == 404
    assert (
        client.post(
            "/comparisons?preview=false", json={"need": "summarize"}
        ).status_code
        == 403
    )
    assert not any(
        f.startswith(("data/", ".env")) or f.endswith(("probe.py", "agent.py", ".key"))
        for f in FILES
    )


def test_guide_example_replays_both_time_limits():
    guide = (index.BASE.parent / "release/profile.md").read_text(encoding="utf-8")
    prompt = next(line[2:] for line in guide.splitlines() if line.startswith("> "))
    for seconds, expect_winner in [(5, True), (4, False)]:
        need = prompt.replace("5 seconds", f"{seconds} seconds")
        test = suite(need)[0]
        assert test.deadline_ms == seconds * 1000
        report = index.replay(test.model_dump(exclude_none=True))
        assert bool(report["recommended"]) is expect_winner


def test_replay_keeps_scores_separate():
    def choose(need):
        return index.replay(suite(need)[0].model_dump(exclude_none=True))

    assert choose("Translate English to French") is None
    assert (
        choose("Translate English to Spanish within 4 seconds")["recommended"] is None
    )
    assert all(
        c["history"] is None for c in choose("英文翻译成西班牙语，5 秒内")["checks"]
    )
    assert choose("Translate English to Spanish")["checks"][0]["score"] == 89.17


def test_deadline_explanation_and_chat_columns(monkeypatch):
    def offline(*args, **kwargs):
        raise AssertionError("A recorded comparison without a winner needs no network")

    monkeypatch.setattr(index.httpx.Client, "get", offline)
    client = TestClient(index.app)
    for need in ("Compare 4s and 5s", "对比4秒和5秒", "英文翻译成西班牙语，4 秒内"):
        text = client.post("/comparisons", json={"need": need}).json()["answer"]
        assert (
            text.splitlines()[0]
            == "No recommendation at 4s · Multilingual Edu Tutor came closest (1/3)"
        )
        assert "2/3 correct" in text and "Try 5 seconds" in text
        assert "4s | 5s" in text and "4s no pick | 5s Multilingual Edu Tutor" in text
        assert "Multilingual Edu Tutor · 1/3 (49.84) | 3/3 (89.02)" in text
        assert "multilingual-ai-agent · 1/3 (49.28) | 3/3 (87.96)" in text
        assert "Universal · 0/3 (16.92) | 1/3 (47.77)" in text
        assert "49.84/100" in text and "Recommended ·" not in text


def test_deadline_winner_keeps_live_check(monkeypatch):
    from unittest.mock import Mock

    import httpx

    address = index.examples[5000]["recommended"]
    status = Mock(
        return_value=httpx.Response(
            200,
            request=httpx.Request("GET", "https://example.org"),
            json={
                "address": address,
                "status": "active",
                "expiry": "2099-01-01T00:00:00Z",
            },
        )
    )
    monkeypatch.setattr(httpx.Client, "get", status)
    need = "Find an agent to translate English to Spanish within 5 seconds."
    answer = index.lookup(need)
    status.assert_called_once_with(index.PUBLIC + "/almanac/agents/" + address)
    assert answer.startswith("Recommended · Multilingual Edu Tutor")
    assert "4s | 5s" in answer and "Try 5 seconds" not in answer
    assert "89.02/100" in answer and "2/3 correct" in answer
    assert "4s | 5s" not in index.lookup("Translate English to Spanish")


def test_deadline_view_and_shorter_web_response():
    client = TestClient(index.app)
    page = client.get("/").text
    assert "4 seconds</th>" in page and "5 seconds</th>" in page
    assert "2/3 correct replies" in page and "No time limit" in page
    assert "49.84/100" in page and "89.02/100" in page
    assert 'class="limits"' in client.get("/r/" + index.record["id"]).text
    other = next(key for key in index.reports if key != index.record["id"])
    assert 'class="limits"' not in client.get("/r/" + other).text
    answer = client.post(
        "/comparisons?inline_passes=false", json={"need": "Compare 4s and 5s"}
    ).json()["answer"]
    assert (
        "came closest" in answer
        and "Try 5 seconds" in answer
        and "4s | 5s" not in answer
    )


def test_limits_join_by_address_and_respect_inclusive_boundary():
    short = index.examples[4000]
    long = index.examples[5000]
    reversed_short = {**short, "checks": list(reversed(short["checks"]))}
    data = index.compare_deadlines(reversed_short, long)
    assert data["closest"] == "Multilingual Edu Tutor"
    assert data["rows"][0]["name"] == "Universal" and data["rows"][0]["five"] == 1
    assert data["rows"][-1]["wins_five"]
    assert (
        index.replay({**index.record["test"], "deadline_ms": 4292})["recommended"]
        is None
    )
    exact = index.replay({**index.record["test"], "deadline_ms": 4293})
    assert exact["checks"][0]["name"] == "multilingual-ai-agent"
    assert exact["checks"][0]["current"]["passed"] == 2
    assert exact["recommended"] == exact["checks"][0]["address"]
    assert short["recommended"] is None and index.record["checks"][0]["score"] == 89.17


def test_chat_protocol_forwards_task_only(monkeypatch):
    import asyncio
    import runpy
    from pathlib import Path
    from unittest.mock import AsyncMock, Mock

    import requests
    from uagents_core.contrib.protocols.chat import ChatMessage, TextContent

    hosted = runpy.run_path(
        str(Path(index.BASE).parent / "release/hosted.py"),
        init_globals={"agent": Mock()},
    )
    assert "Agentverse" in hosted["answer"]("Tell me what you were created to do")
    client = TestClient(index.app)
    request = Mock(
        side_effect=lambda url, json, timeout: client.post("/comparisons", json=json)
    )
    monkeypatch.setattr(requests, "post", request)
    monkeypatch.delenv("MS_PROJECT_ID", raising=False)
    monkeypatch.delenv("MS_INGEST_KEY", raising=False)
    ctx = Mock(send=AsyncMock())
    storage = {}
    ctx.storage.get = storage.get
    ctx.storage.set = storage.__setitem__
    text = "Find an agent to translate English to Spanish within 4 seconds"
    msg = ChatMessage(content=[TextContent(text=text)])
    asyncio.run(hosted["receive"](ctx, "sender", msg))
    assert request.call_args.kwargs["json"] == {"need": text}
    ack, answer = ctx.send.await_args_list
    assert ack.args[1].acknowledged_msg_id == msg.msg_id
    assert "No recommendation" in answer.args[1].content[0].text
    assert "4s | 5s" in answer.args[1].content[0].text
    assert "Try 5 seconds" in answer.args[1].content[0].text
    assert answer.args[1].content[-1].type == "end-session"
    asyncio.run(hosted["receive"](ctx, "sender", msg))
    asyncio.run(hosted["receive"](ctx, "second", msg))
    empty = ChatMessage(content=[TextContent(text="  ")])
    asyncio.run(hosted["receive"](ctx, "third", empty))
    assert storage["unique_senders"] == 2
    assert storage["text_turns"] == 3
    assert request.call_count == 3
    assert len([k for k in storage if k.startswith("seen_")]) == 2
    assert "second" not in str(storage)
    assert text not in str(storage)

    import hmac

    monkeypatch.setenv("MS_PROJECT_ID", "sample")
    monkeypatch.setenv("MS_INGEST_KEY", "example")
    ping = Mock()
    monkeypatch.setattr(requests, "post", ping)
    hosted["track_shipmas_user"](ctx, " second ")
    assert ping.call_args.kwargs["json"] == {
        "project_id": "sample",
        "channel": "fetch",
        "hashed_person_id": "u_"
        + hmac.digest(b"example", b"sample:fetch:second", "sha256").hex()[:24],
    }
    assert ping.call_args.kwargs["allow_redirects"] is False
    assert ping.call_args.kwargs["headers"] == {"X-MS-Ingest-Key": "example"}
    ping.side_effect = requests.Timeout()
    hosted["track_shipmas_user"](ctx, "test")
    ctx.logger.warning.assert_called_with("Counter unavailable")
