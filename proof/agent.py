"""Agent Chat Protocol entry point for ASI:One."""

import asyncio
import os
import re
from pathlib import Path

from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    TextContent,
    chat_protocol_spec,
)

from agentproof import probe
from agentproof.compare import summary
from agentproof.legacy import summarize
from agentproof.plans import MatchError
from agentproof.reports import latest

from .service import check, interpret
from .workflow import Workflow, WorkflowError

HELP = (
    'Describe a skill, for example "Find an agent to translate English to Spanish". '
    'Ask "compare agents" for the latest recorded Agentverse results. '
    "Send one public test URL and a workflow with an expected result. "
    'Try: https://demo.proofofuse.test/tasks Enter "Oats" in "New task", click "Add", then verify "Oats" is visible. '
    'Or try "check broken invoice". Use synthetic data only.'
)
chat = Protocol(spec=chat_protocol_spec)


def with_evidence(text, receipt):
    base = os.getenv("PROOF_PUBLIC_URL", "").rstrip("/")
    link = (
        f"Signed evidence {base}/r/{receipt['id']}"
        if base
        else f"Receipt {receipt['id']}"
    )
    return text + "\n" + link


def answer(text, *, allow_live=False):
    if not text or len(text) > 3600 or text.lower() in {"help", "hi", "hello"}:
        return HELP
    if text.strip().lower() in {"compare agents", "agentproof", "agent report"}:
        receipt = latest()
        result = (
            "Recorded comparison · " + receipt["created"] + "\n" + summary(receipt)
            if receipt["job"]["target"] == "comparison"
            else summarize(receipt)
        )
        return with_evidence(result, receipt)
    links = list(re.finditer(r"https?://[^\s<>]+", text, re.IGNORECASE))
    if links:
        if len(links) != 1:
            return HELP
        link = links[0]
        url = link.group().rstrip(".,;)")
        workflow = (text[: link.start()] + " " + text[link.end() :]).strip(" :,-–—\n")
        workflow = re.sub(
            r"^(?:test|check|visit|open|go to)\s*(?:and |then |$)",
            "",
            workflow,
            flags=re.IGNORECASE,
        ).strip()
        if not workflow:
            return HELP
        try:
            receipt = check(Workflow(url=url, workflow=workflow))
        except WorkflowError as exc:
            return str(exc)
        except ValueError:
            return HELP
        lines = [
            f"{receipt['verdict']} · Browser workflow · {receipt['ms'] / 1000:.2f}s",
            receipt["reason"],
        ]
        for c in receipt["checks"]:
            lines.append(f"{c['field']} {c['expected']}: {c['actual'][:160]}")
        planner = receipt["planner"]
    else:
        if "://" in text:
            return HELP
        if not re.match(
            r"^(?:(?:check|test|verify) )?(?:sample|broken|staging)\b",
            text,
            re.IGNORECASE,
        ):
            if not allow_live:
                return "Live comparisons are restricted to configured senders. " + HELP
            if not 2 <= len(text) <= 600:
                return "Describe one skill in 2 to 600 characters."
            try:
                receipt = probe.run(text)
            except MatchError as exc:
                return str(exc)
            return with_evidence(summary(receipt), receipt)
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
    return with_evidence("\n".join(lines), receipt)


@chat.on_message(ChatMessage)
async def receive(ctx: Context, sender: str, msg: ChatMessage):
    await ctx.send(sender, ChatAcknowledgement(acknowledged_msg_id=msg.msg_id))
    text = " ".join(c.text for c in msg.content if isinstance(c, TextContent)).strip()
    try:
        allowed = {
            s.strip()
            for s in os.getenv("AGENTPROOF_CHAT_SENDERS", "").split(",")
            if s.strip()
        }
        if sender in allowed:
            result = await asyncio.to_thread(answer, text, allow_live=True)
        else:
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
        name="AgentProof",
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
