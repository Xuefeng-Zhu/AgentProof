"""Agent Chat Protocol entry point for ASI:One."""

import asyncio
import os
from pathlib import Path

from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    TextContent,
    chat_protocol_spec,
)

from .service import check, interpret

HELP = (
    "I verify invoice PDF exports in a fresh browser. Try “check sample invoice” "
    "or “check broken invoice 3 at $24.50”. Only operator-approved targets are supported."
)
chat = Protocol(spec=chat_protocol_spec)


def answer(text):
    if (
        not text
        or len(text) > 500
        or text.lower() in {"help", "hi", "hello"}
        or "://" in text
    ):
        return HELP
    try:
        order, planner = interpret(text)
    except ValueError:
        return HELP
    if order.target == "staging" and not os.getenv("PROOF_STAGING_URL"):
        return "No staging app is configured. " + HELP
    receipt = check(order, planner)
    job = receipt["job"]
    lines = [
        f"{receipt['verdict']} · {order.target} invoice · {receipt['backend']} browser · {receipt['ms'] / 1000:.2f}s",
        f"{job['ref']} · {job['qty']} × ${job['price']}",
        receipt["reason"],
    ]
    for c in receipt["checks"]:
        if c["field"] == "Total" or not c["ok"]:
            lines.append(
                f"{c['field']} expected {c['expected']}, PDF shows {c['actual']}."
            )
    if planner:
        lines.append(f"Token Factory · {planner['model']} · {planner['ms']} ms")
    base = os.getenv("PROOF_PUBLIC_URL", "").rstrip("/")
    lines.append(
        f"Signed evidence {base}/r/{receipt['id']}"
        if base
        else f"Receipt {receipt['id']}"
    )
    return "\n".join(lines)


@chat.on_message(ChatMessage)
async def receive(ctx: Context, sender: str, msg: ChatMessage):
    await ctx.send(sender, ChatAcknowledgement(acknowledged_msg_id=msg.msg_id))
    text = " ".join(c.text for c in msg.content if isinstance(c, TextContent)).strip()
    try:
        result = await asyncio.wait_for(asyncio.to_thread(answer, text), timeout=18)
    except Exception as e:  # noqa: BLE001 - always send an inconclusive response on provider errors
        ctx.logger.warning("Check incomplete (%s)", type(e).__name__)
        result = "INCONCLUSIVE · Could not finish the check. Try again or ask for help."
    await ctx.send(sender, ChatMessage(content=[TextContent(text=result)]))


@chat.on_message(ChatAcknowledgement)
async def acknowledge(ctx: Context, sender: str, msg: ChatAcknowledgement):
    pass


def build_agent():
    if not os.getenv("PROOF_AGENT_SEED"):
        raise RuntimeError("Set PROOF_AGENT_SEED to a stable, private agent seed.")
    agent = Agent(
        name="ProofOfUse",
        seed=os.environ["PROOF_AGENT_SEED"],
        mailbox=True,
        port=int(os.getenv("PROOF_AGENT_PORT", "8001")),
        enable_agent_inspector=False,
        readme_path=str(Path(__file__).with_name("agent.md")),
        description=HELP,
    )
    agent.include(chat, publish_manifest=True)
    return agent


if __name__ == "__main__":
    build_agent().run()
