"""Build locally signed receipts and serve the initial, pinned sample offline."""

import json
import secrets
from datetime import UTC, datetime
from pathlib import Path

from proof.evidence import key_for, persist, verify
from proof.service import ROOT

SAMPLE = Path(__file__).resolve().parents[1] / "docs" / "agentproof.zip"
COMPARISON = SAMPLE.with_name("translation.zip")
SAMPLE_KEY = "e6f70c9c7d8eab1ddbd9868f04d1e0ccf0efbbf0f09bb67c4e44d93ffd8f0a0e"


def save(exchange, root=ROOT):
    from .compare import evaluate_match
    from .legacy import evaluate_run

    raw = json.dumps(exchange, indent=2).encode()
    result = evaluate_match(raw) if "test" in exchange else evaluate_run(raw)
    started = [c["started"] for c in result["checks"] if c["started"]]
    receipt = {
        "id": secrets.token_hex(12),
        "job": {"target": "comparison" if "test" in exchange else "agentproof"},
        "created": min(started)[:19] + "Z"
        if started
        else datetime.now(UTC).isoformat(timespec="seconds"),
        **result,
    }
    persist(root, receipt, {"exchange.json": raw})
    (root / "last-benchmark").write_text(receipt["id"])
    return receipt


def latest(root=ROOT):
    marker = root / "last-benchmark"
    if marker.exists():
        rid = marker.read_text().strip()
        if len(rid) != 24 or not all(c in "0123456789abcdef" for c in rid):
            raise ValueError("Invalid benchmark ID")
        path = root / (rid + ".zip")
        return verify(path, key_for(root).public_key().public_bytes_raw().hex())
    return verify(COMPARISON, SAMPLE_KEY)
