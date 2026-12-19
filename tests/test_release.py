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
    client = TestClient(index.app)
    request = Mock(
        side_effect=lambda url, json, timeout: client.post("/comparisons", json=json)
    )
    monkeypatch.setattr(requests, "post", request)
    ctx = AsyncMock()
    text = "Find an agent to translate English to Spanish within 4 seconds"
    msg = ChatMessage(content=[TextContent(text=text)])
    asyncio.run(hosted["receive"](ctx, "sender", msg))
    assert request.call_args.kwargs["json"] == {"need": text}
    ack, answer = ctx.send.await_args_list
    assert ack.args[1].acknowledged_msg_id == msg.msg_id
    assert "No recommendation" in answer.args[1].content[0].text
    assert answer.args[1].content[-1].type == "end-session"
