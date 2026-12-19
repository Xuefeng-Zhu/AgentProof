"""Verify the separate, synchronous delivery checks using Fetch.ai's SDK."""

import json
from pathlib import Path

from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    TextContent,
)
from uagents_core.envelope import Envelope

from .legacy import TARGETS, messages

RECORD = Path(__file__).resolve().parents[1] / "docs" / "delivery.json"


def verify_delivery(pair, address):
    sent = Envelope.model_validate(pair["request"])
    received = Envelope.model_validate(pair["ack"])
    if not sent.verify() or not received.verify():
        raise ValueError("Invalid envelope signature")
    question = ChatMessage.model_validate_json(sent.decode_payload())
    ack = ChatAcknowledgement.model_validate_json(received.decode_payload())
    if not (
        sent.target == address == received.sender
        and sent.sender == received.target
        and sent.session == received.session
        and ack.acknowledged_msg_id == question.msg_id
        and len(question.content) == 1
        and isinstance(question.content[0], TextContent)
        and question.content[0].text == messages(137)[address]
    ):
        raise ValueError("Delivery does not match the requested check")
    return question.msg_id


if __name__ == "__main__":
    for target, item in zip(TARGETS, json.loads(RECORD.read_bytes()), strict=True):
        print(
            TARGETS[target],
            "· signed acknowledgement verified ·",
            verify_delivery(item, target),
        )
