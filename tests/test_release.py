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
