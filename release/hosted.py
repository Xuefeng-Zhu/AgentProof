"""Agentverse injects the hosted agent instance when loading this file."""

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

SITE = "http://127.0.0.1:8766"  # Set to the deployed HTTPS origin before upload.
HELP = (
    "What do you need an agent to do? Try 'Find an agent to translate English to Spanish within 5 seconds' "
    "or 'Find agents to summarize meeting notes'. Use public task descriptions only."
)
proto = Protocol(spec=chat_protocol_spec)


def answer(text):
    if not 2 <= len(text) <= 600 or text.lower() in ("hi", "hello", "help"):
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


@proto.on_message(ChatAcknowledgement)
async def acknowledge(ctx: Context, sender: str, msg: ChatAcknowledgement):
    pass


agent.include(proto, publish_manifest=True)  # noqa: F821
