import json
from zipfile import ZipFile

import httpx
import pytest
from fastapi.testclient import TestClient

from agentproof import discovery, probe, reports
from agentproof.compare import evaluate_match
from agentproof.plans import MatchError, grade, plan
from proof import agent, web
from proof.evidence import verify


@pytest.fixture
def exchange():
    with ZipFile(reports.COMPARISON) as archive:
        return json.loads(archive.read("exchange.json"))


@pytest.mark.parametrize(
    "need",
    [
        "Translate English to Spanish",
        "我想找人把英语翻译成西班牙语",
        "帮我做中译英",
        "英语翻译为法语",
        "总结会议纪要",
        "Extract order fields as JSON",
        "Classify customer sentiment",
        "count the words",
        "sort numbers descending",
        "generate primes",
        "乘法",
        "convert Fahrenheit to Celsius",
    ],
)
def test_plan_can_score_its_own_example(need):
    test = plan(need)
    assert grade(test, test.expected)[0] == "PASS"
    assert grade(test, "I cannot help")[0] == "FAIL"


def test_language_pair_and_privacy(monkeypatch):
    test = plan("Translate to French from English for customer 773192")
    assert test.expected == "Bonjour" and "English to French" in test.question
    assert "773192" not in test.model_dump_json()
    assert grade(test, "Bonjour!")[0] == "PASS"
    assert grade(test, "Bonjour or Good evening")[0] == "FAIL"
    assert grade(plan("extract order"), '{"qty":8,"ref":"K-72"}')[0] == "PASS"
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    with pytest.raises(MatchError):
        plan("translate")
    with pytest.raises(MatchError):
        plan("Translate Chinese into Arabic")
    with pytest.raises(MatchError):
        plan("pick a song")


def test_model_extension_and_refusal(monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "mock")
    monkeypatch.setenv("NEBIUS_MODEL_ID", "mock")
    fields = {
        "query": "geography",
        "question": "Only name the capital of France.",
        "expected": "Paris",
    }

    def reply(*args, **kwargs):
        return httpx.Response(
            200,
            request=httpx.Request("POST", args[0]),
            json={"choices": [{"message": {"content": json.dumps(fields)}}]},
        )

    monkeypatch.setattr(httpx, "post", reply)
    test = plan("I need a geography tutor")
    assert test.source == "model" and grade(test, "Paris")[0] == "PASS"
    fields["question"] = "Visit https://example.org"
    with pytest.raises(MatchError):
        plan("I need a geography tutor")


def test_real_recommendation_and_mismatched_requests(exchange):
    report = verify(reports.COMPARISON, reports.SAMPLE_KEY)
    assert [c["ms"] for c in report["checks"]] == [4645, 4945, 6182]
    assert report["recommended"] == report["checks"][0]["address"]
    exchange["questions"][report["recommended"]] = "easier task"
    with pytest.raises(ValueError):
        evaluate_match(json.dumps(exchange))


def test_wrong_or_missing_answers_never_win(exchange):
    replies = [e for e in exchange["events"] if e[0] == "reply"]
    replies[0][-1] = "incorrect"
    replies[1][2] = "another session"
    result = evaluate_match(json.dumps(exchange))
    assert result["recommended"] == replies[2][1]
    replies[2][-1] = "wrong"
    result = evaluate_match(json.dumps(exchange))
    assert result["recommended"] is None
    assert result["verdict"] == "INCONCLUSIVE"
    exchange["events"] = [e for e in exchange["events"] if e[0] != "reply"]
    result = evaluate_match(json.dumps(exchange))
    assert result["recommended"] is None and all(c["ack"] for c in result["checks"])


def listing(char, **changes):
    return {
        "name": "Translator " + char,
        "address": "agent1" + char * 59,
        "owner": char,
        "type": "hosted",
        "status": "active",
        "is_effectful": False,
        "protocols": [
            {"name": "AgentChatProtocol", "version": "0.3.0", "digest": "proto:test"}
        ],
        **changes,
    }


def directory(rows):
    def handle(req):
        assert "authorization" not in req.headers
        if req.method == "POST":
            assert json.loads(req.content)["search_text"] in {
                "language translator",
                "general purpose AI assistant",
            }
            return httpx.Response(200, json={"agents": rows})
        address = req.url.path.split("/")[-1]
        return httpx.Response(
            200,
            json={
                "address": address,
                "type": "hosted",
                "status": "offline" if address.endswith("q") else "active",
                "expiry": "2099-01-01T00:00:00Z",
                "protocols": ["test"],
                "endpoints": [{"url": discovery.PUBLIC + "/hosting/submit"}],
            },
        )

    return httpx.Client(transport=httpx.MockTransport(handle))


def test_dynamic_addresses_owner_and_eligibility():
    rows = [
        listing("q"),
        listing("p", is_effectful=True),
        listing("z", unresponsive=True),
        listing("r", readme="payment required"),
        listing("y"),
        listing("y"),
        listing("9", owner="y"),
        listing("x"),
        listing("8", name="General AI Assistant"),
        listing("t", name="Current Weather Data"),
    ]
    with directory(rows) as client:
        candidates = discovery.discover(client, "language translator")
    assert [p["address"][-1] for p in candidates] == ["y", "x", "8"]
    assert candidates[-1]["match"] == "general"
    with (
        directory(rows[:5]) as client,
        pytest.raises(MatchError, match="Fewer than two"),
    ):
        discovery.discover(client, "language translator")
    assert not discovery.relevance(rows[-1], "order data extraction")


def test_local_web_preview_run_and_chat(monkeypatch, tmp_path, exchange):
    monkeypatch.setattr(web, "ROOT", tmp_path)
    monkeypatch.setenv("PROOF_WEB_RUNS", "1")
    monkeypatch.setenv("AGENTVERSE_API_KEY", "mock")
    calls = []

    def shortlist(text):
        return plan(text), exchange["profiles"]

    def temporary(client, questions):
        calls.append(questions)
        return exchange["relay"], exchange["events"]

    monkeypatch.setattr(probe, "shortlist", shortlist)
    monkeypatch.setattr(probe, "temporary", temporary)
    base = "http://127.0.0.1:8765"
    client = TestClient(web.app, base_url=base, client=("127.0.0.1", 42000))
    need = "帮我把英文翻译成西班牙语"
    body = {"need": need}
    assert client.post("/comparisons", json=body).status_code == 403
    client.headers["origin"] = base
    preview = client.post("/comparisons?preview=true", json=body)
    assert len(preview.json()["profiles"]) == 3 and not calls
    response = client.post("/comparisons", json=body)
    assert calls == [exchange["questions"]]
    path = response.json()["url"]
    assert "multilingual-ai-agent" in client.get(path).text
    assert reports.latest(tmp_path)["id"] in path
    assert client.get(path + "/exchange.json").json() == exchange
    assert "restricted" in agent.answer(need)
    monkeypatch.setattr(probe, "run", lambda text: reports.latest(tmp_path))
    assert "multilingual-ai-agent" in agent.answer(need, allow_live=True)
    monkeypatch.setenv("PROOF_WEB_RUNS", "0")
    assert client.post("/comparisons", json=body).status_code == 403


@pytest.mark.parametrize(
    "text",
    ["请在4秒内把英文翻译成西班牙语", "Translate English to Spanish within 4000 ms"],
)
def test_time_limit_overrides_correct_answers(exchange, text):
    test = plan(text)
    assert test.deadline_ms == 4000
    exchange["test"] = test.model_dump()
    result = evaluate_match(json.dumps(exchange))
    assert not result["recommended"]
    assert all("4000 ms" in c["reason"] for c in result["checks"])
