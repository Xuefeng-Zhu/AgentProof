"""Find and compare public Agentverse agents over three distinct rounds."""

import argparse
import json
import os
import re
import time
from uuid import uuid4

import httpx
from dotenv import load_dotenv

from .compare import summary
from .discovery import ADDRESS, MAX_CANDIDATES, PUBLIC, discover
from .plans import ROUNDS, MatchError, suite
from .reports import save

HOST = PUBLIC + "/hosting/agents"


def relay_code(requests):
    # Only synthetic messages and public addresses go into the hosted code.
    return (
        """from datetime import datetime, timezone
from uuid import uuid4
from uagents import Context, Protocol
from uagents_core.contrib.protocols.chat import ChatMessage, ChatAcknowledgement, TextContent, chat_protocol_spec
import json

REQUESTS = """
        + repr(requests)
        + """
proto = Protocol(spec=chat_protocol_spec)

def record(ctx,kind,addr,data):
    session=str(ctx.session)
    index=ctx.storage.get(session)
    if index is not None:
        ctx.logger.info("AP_EVENT " + json.dumps([kind,addr,session,datetime.now(timezone.utc).isoformat(),data,str(index)]))

@agent.on_interval(period=12.0)
async def ask(ctx: Context):
    # Each interval gets a fresh session. Reserve its index before sending.
    index=ctx.storage.get("round") or 0
    if index>=len(list(REQUESTS.values())[0]) or ctx.storage.get(str(ctx.session)) is not None:
        return
    ctx.storage.set("round",index+1)
    ctx.storage.set(str(ctx.session),index)
    for addr, questions in REQUESTS.items():
        question=questions[index]
        msg=ChatMessage(timestamp=datetime.now(),msg_id=uuid4(),content=[TextContent(type="text",text=question)])
        record(ctx,"request",addr,str(msg.msg_id))
        await ctx.send(addr,msg)

@proto.on_message(ChatAcknowledgement)
async def ack(ctx: Context,sender: str,msg: ChatAcknowledgement):
    if sender in REQUESTS:
        record(ctx,"ack",sender,str(msg.acknowledged_msg_id))

@proto.on_message(ChatMessage)
async def answer(ctx: Context,sender: str,msg: ChatMessage):
    if sender in REQUESTS:
        text=" ".join(c.text for c in msg.content if isinstance(c,TextContent))
        record(ctx,"reply",sender,text if len(text)<=800 else "[Response too long]")
        await ctx.send(sender,ChatAcknowledgement(timestamp=datetime.now(),acknowledged_msg_id=msg.msg_id))

agent.include(proto,publish_manifest=True)
"""
    )


def events(logs, questions):
    result = []
    for row in logs:
        line = row["log_entry"]
        if "AP_EVENT " not in line:
            continue
        try:
            event, _ = json.JSONDecoder().raw_decode(line.split("AP_EVENT ", 1)[1])
        except ValueError:
            continue
        if (
            isinstance(event, list)
            and len(event) == 6
            and all(isinstance(x, str) for x in event)
            and event[1] in questions
            and event[5] in {str(i) for i in range(ROUNDS)}
            and event not in result
        ):
            result.append(event)
    return sorted(result, key=lambda e: e[3])


def list_owned(c):
    r = c.get(HOST)
    r.raise_for_status()
    body = r.json()
    rows = body["items"] if isinstance(body, dict) else body
    return {row["address"] for row in rows}


def temporary(c, questions):
    if not 2 <= len(questions) <= MAX_CANDIDATES or not all(
        ADDRESS.fullmatch(a) for a in questions
    ):
        raise ValueError("Expected distinct Agentverse candidates")
    batches = list(questions.values())
    if (
        len(batches[0]) != ROUNDS
        or len(set(batches[0])) != ROUNDS
        or any(b != batches[0] for b in batches)
    ):
        raise ValueError(
            "Every candidate must receive the same three distinct questions"
        )
    before = list_owned(c)
    name = "AgentProof-" + uuid4().hex[:10]
    creation = c.post(HOST, json={"name": name})
    creation.raise_for_status()
    addr = creation.json()["address"]
    if not re.fullmatch("agent1[a-z0-9]{59}", addr) or addr in before:
        raise RuntimeError("Expected a newly created address")
    base = HOST + "/" + addr
    print("Created temporary relay", name, addr, flush=True)
    try:
        files = [
            {"name": "agent.py", "language": "python", "value": relay_code(questions)}
        ]
        c.put(base + "/code", json={"code": json.dumps(files)}).raise_for_status()
        c.post(base + "/start").raise_for_status()
        deadline = time.monotonic() + 46 + 12 * (ROUNDS - 1)
        observed = []
        while time.monotonic() < deadline:
            time.sleep(3)
            r = c.get(base + "/logs/latest")
            r.raise_for_status()
            logs = r.json()
            for event in events(logs, questions):
                if event not in observed:
                    observed.append(event)
            observed.sort(key=lambda event: event[3])
            if all(
                {e[1] for e in observed if e[0] == kind and e[5] == str(i)}
                == set(questions)
                for i in range(ROUNDS)
                for kind in ("request", "reply", "ack")
            ):
                break
        if not observed:
            print("No protocol events received.")
        return addr, observed
    finally:
        try:
            c.post(base + "/stop")
        finally:
            c.delete(base).raise_for_status()
            if addr in list_owned(c):
                raise RuntimeError("Relay still listed: " + addr)
            print("Removed relay and verified absence", flush=True)


def shortlist(need):
    tests = suite(need)
    with httpx.Client(timeout=7) as public:
        candidates = discover(public, tests[0].query)
    return tests, candidates


def run(need, root=None):
    if not os.getenv("AGENTVERSE_API_KEY"):
        raise MatchError("Live comparisons require an Agentverse hosting key.")
    tests, profiles = shortlist(need)
    questions = {p["address"]: [t.question for t in tests] for p in profiles}
    with httpx.Client(
        timeout=15,
        headers={"Authorization": "Bearer " + os.environ["AGENTVERSE_API_KEY"]},
    ) as c:
        relay, observed = temporary(c, questions)
    exchange = {
        "version": 2,
        "profiles": profiles,
        "relay": relay,
        "rounds": [
            {
                "test": test.model_dump(exclude_none=True),
                "questions": {addr: batch[i] for addr, batch in questions.items()},
                "events": [e[:5] for e in observed if e[5] == str(i)],
            }
            for i, test in enumerate(tests)
        ],
    }
    return save(exchange, root) if root is not None else save(exchange)


def main():
    load_dotenv()
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("need", help="Describe the skill to test in English or Chinese")
    args.add_argument(
        "--discover-only",
        action="store_true",
        help="Find candidates without messaging them",
    )
    options = args.parse_args()
    try:
        if options.discover_only:
            tests, profiles = shortlist(options.need)
            for i, test in enumerate(tests, 1):
                print(i, test.question)
            for p in profiles:
                print(p["name"], p["address"], p["match"])
            return
        report = run(options.need)
        print(summary(report))
        print("Report /r/" + report["id"])
    except (MatchError, ValueError) as exc:
        args.error(str(exc))


if __name__ == "__main__":
    main()
