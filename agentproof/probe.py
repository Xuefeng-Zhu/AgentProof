"""Discover two public math agents and check real replies through a disposable relay."""

import argparse
import json
import os
import re
import time
from datetime import UTC, datetime
from uuid import uuid4

import httpx
from dotenv import load_dotenv

from .reports import save
from .score import TARGETS, messages, summarize

HOST = "https://agentverse.ai/v1/hosting/agents"
PUBLIC = "https://agentverse.ai/v1"


def discover(client, address):
    if address not in TARGETS:
        raise ValueError("Unsupported target")
    name = TARGETS[address]
    r = client.post(
        PUBLIC + "/search/agents",
        json={
            "search_text": name,
            "filters": {"state": ["active"], "agent_type": ["hosted"]},
            "limit": 20,
        },
    )
    r.raise_for_status()
    a = next((item for item in r.json()["agents"] if item["address"] == address), None)
    if (
        not a
        or a["name"] != name
        or a.get("is_effectful") is not False
        or a["status"] != "active"
    ):
        raise ValueError(f"No eligible listing for {name}")
    chat = next(
        p
        for p in a["protocols"]
        if p["name"] == "AgentChatProtocol" and p["version"] == "0.3.0"
    )
    r = client.get(PUBLIC + "/almanac/agents/" + address)
    r.raise_for_status()
    info = r.json()
    if (
        info["address"] != address
        or info["type"] != "hosted"
        or info["status"] != "active"
        or datetime.fromisoformat(info["expiry"]) <= datetime.now(UTC)
        or chat["digest"].removeprefix("proto:") not in info["protocols"]
        or not any(ep["url"] == PUBLIC + "/hosting/submit" for ep in info["endpoints"])
    ):
        raise ValueError(f"Almanac registration unavailable for {name}")
    return {
        "name": name,
        "address": address,
        "protocol": chat["version"],
        "expiry": info["expiry"],
    }


def relay_code(requests):
    # Only the fixed benchmark messages and public addresses go into the hosted code.
    return (
        """from datetime import datetime
from uuid import uuid4
from uagents import Context, Protocol
from uagents_core.contrib.protocols.chat import ChatMessage, ChatAcknowledgement, TextContent, chat_protocol_spec
import json

REQUESTS = """
        + repr(requests)
        + """
proto = Protocol(spec=chat_protocol_spec)

def record(ctx,kind,addr,data):
    ctx.logger.info("AP_EVENT " + json.dumps([kind,addr,str(ctx.session),datetime.utcnow().isoformat(),data]))

@agent.on_event("startup")
async def ask(ctx: Context):
    for addr, question in REQUESTS.items():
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


def events(logs):
    result = []
    for row in logs:
        line = row["log_entry"]
        if "AP_EVENT " not in line:
            continue
        try:
            event, _ = json.JSONDecoder().raw_decode(line.split("AP_EVENT ", 1)[1])
        except ValueError:
            continue
        if len(event) == 5 and event[1] in TARGETS and event not in result:
            result.append(event)
    return sorted(result, key=lambda e: e[3])


def list_owned(c):
    r = c.get(HOST)
    r.raise_for_status()
    body = r.json()
    rows = body["items"] if isinstance(body, dict) else body
    return {row["address"] for row in rows}


def temporary(c, questions):
    if set(questions) != set(TARGETS):
        raise ValueError("Expected both benchmark targets")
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
        deadline = time.monotonic() + 46
        observed = []
        while time.monotonic() < deadline:
            time.sleep(3)
            r = c.get(base + "/logs/latest")
            r.raise_for_status()
            logs = r.json()
            observed = events(logs)
            if all(
                {e[1] for e in observed if e[0] == kind} == set(questions)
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


def main():
    load_dotenv()
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--number", type=int, default=137)
    args.add_argument(
        "--discover-only",
        action="store_true",
        help="Check listings without creating a relay or contacting agents",
    )
    options = args.parse_args()
    number = options.number
    questions = messages(number)
    with httpx.Client(timeout=12) as public:
        profiles = [discover(public, a) for a in TARGETS]
    print("Discovered", profiles, flush=True)
    if options.discover_only:
        return
    if not os.getenv("AGENTVERSE_API_KEY"):
        args.error(
            "Live checks require AGENTVERSE_API_KEY with Hosted Agents write access."
        )
    with httpx.Client(
        timeout=15,
        headers={"Authorization": "Bearer " + os.environ["AGENTVERSE_API_KEY"]},
    ) as c:
        relay, observed = temporary(c, questions)
    report = save(
        {
            "number": number,
            "profiles": profiles,
            "questions": questions,
            "relay": relay,
            "events": observed,
        }
    )
    print(summarize(report))
    print("Report /r/" + report["id"])


if __name__ == "__main__":
    main()
