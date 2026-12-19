"""Agentverse injects the hosted agent instance when loading this file."""

import hmac
import os
from datetime import datetime
from uuid import uuid4

import requests
from uagents import Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    EndSessionContent,
    TextContent,
    chat_protocol_spec,
)

SITE = "https://agentproof-fetch.vercel.app"
HELP = (
    "I find live Agentverse candidates and replay signed translation tests against your deadline. Try 'Find an agent to translate English to Spanish within 5 seconds' "
    "or 'Find agents to summarize meeting notes'. Use public task descriptions only."
)
proto = Protocol(spec=chat_protocol_spec)


# Adapted from nerdconf/shipmas-starter, fetch-agent/fetch_users_ping.py.
# Only real, nonempty inbound chat turns reach this hook, after the reply.
def count_user(ctx, sender):
    # Keep only an address pseudonym and aggregate totals in this agent's storage.
    # A separate random key avoids linking these identifiers to contest exports.
    try:
        salt = ctx.storage.get("counter_salt")
        if not salt:
            salt = str(uuid4()) + str(uuid4())
            ctx.storage.set("counter_salt", salt)
        digest = hmac.new(
            salt.encode("utf-8"), sender.strip().encode("utf-8"), "sha256"
        ).hexdigest()
        marker = "seen_" + digest[:24]
        total = ctx.storage.get("unique_senders") or 0
        if not ctx.storage.get(marker):
            ctx.storage.set(marker, True)
            total += 1
            ctx.storage.set("unique_senders", total)
        turns = (ctx.storage.get("text_turns") or 0) + 1
        ctx.storage.set("text_turns", turns)
        ctx.logger.info(
            "Anonymous totals: senders=" + str(total) + " turns=" + str(turns)
        )
    except Exception as exc:  # noqa: BLE001 - counting cannot interrupt chat
        ctx.logger.warning("Local count unavailable: " + type(exc).__name__)


def track_shipmas_user(ctx, sender):
    try:
        project = os.getenv("MS_PROJECT_ID", "").strip()
        key = os.getenv("MS_INGEST_KEY", "").strip()
        if not (project and key and sender.strip()):
            return
        digest = hmac.new(
            key.encode("utf-8"),
            (project + ":fetch:" + sender.strip()).encode("utf-8"),
            "sha256",
        ).hexdigest()
        response = requests.post(
            "https://app.merryshipmas.com/api/v1/public/users",
            headers={"X-MS-Ingest-Key": key},
            json={
                "project_id": project,
                "channel": "fetch",
                "hashed_person_id": "u_" + digest[:24],
            },
            timeout=3,
            allow_redirects=False,
        )
        ctx.logger.info("Counter HTTP " + str(response.status_code))
    except Exception:  # noqa: BLE001 - never expose a credential in error logs
        ctx.logger.warning("Counter unavailable")


def answer(text):
    if not 2 <= len(text) <= 600 or text.lower().rstrip(".?!") in (
        "hi",
        "hello",
        "help",
        "tell me what you were created to do",
        "what do you do",
    ):
        return HELP
    try:
        response = requests.post(SITE + "/comparisons", json={"need": text}, timeout=12)
        if response.status_code == 200:
            return response.json()["answer"] + "\nSigned translation evidence · " + SITE
        if response.status_code == 422:
            detail = response.json()["detail"]
            if isinstance(detail, str):
                return detail
    except (requests.RequestException, ValueError, KeyError, TypeError):
        pass
    return (
        "Live lookup unavailable. Please retry or inspect the signed report at " + SITE
    )


@proto.on_message(ChatMessage)
async def receive(ctx: Context, sender: str, msg: ChatMessage):
    await ctx.send(
        sender,
        ChatAcknowledgement(timestamp=datetime.now(), acknowledged_msg_id=msg.msg_id),
    )
    text = " ".join(c.text for c in msg.content if isinstance(c, TextContent)).strip()
    if not text:
        return
    result = answer(text)
    await ctx.send(
        sender,
        ChatMessage(
            timestamp=datetime.now(),
            msg_id=uuid4(),
            content=[
                TextContent(type="text", text=result),
                EndSessionContent(type="end-session"),
            ],
        ),
    )

    count_user(ctx, sender)
    track_shipmas_user(ctx, sender)


@proto.on_message(ChatAcknowledgement)
async def acknowledge(ctx: Context, sender: str, msg: ChatAcknowledgement):
    pass


agent.include(proto, publish_manifest=True)  # noqa: F821
