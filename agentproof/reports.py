"""Build locally signed receipts and serve the initial, pinned sample offline."""

import json
import secrets
from datetime import UTC, datetime
from zipfile import BadZipFile, ZipFile

from cryptography.exceptions import InvalidSignature

from proof.evidence import key_for, persist, verify
from proof.service import ROOT

from .catalog import (
    COMPARISON,  # noqa: F401
    SAMPLE,  # noqa: F401
    SAMPLE_KEY,
    SERIES,
    grouped_history,
    rankings,
)
from .reputation import skill_key


def verified_comparisons(root):
    if not (root / "signing.key").is_file():
        return
    issuer = key_for(root).public_key().public_bytes_raw().hex()
    for archive in root.glob("?" * 24 + ".zip"):
        try:
            with ZipFile(archive) as z:
                if "exchange.json" not in z.namelist():
                    continue
            prior = verify(archive, issuer)
            if prior["id"] == archive.stem and prior["job"]["target"] == "comparison":
                yield prior
        except (BadZipFile, InvalidSignature, KeyError, ValueError, OSError):
            continue


def history(root, test, profiles):
    addresses = {p["address"] for p in profiles}
    return {
        addr: rows
        for _, addr, rows in grouped_history(
            verified_comparisons(root), skill=skill_key(test), addresses=addresses
        )
    }


def leaderboard(root):
    return rankings(verified_comparisons(root))


def save(exchange, root=ROOT):
    from .compare import evaluate_match
    from .legacy import evaluate_run

    if "rounds" in exchange:
        exchange = {
            **exchange,
            "history": history(
                root, exchange["rounds"][0]["test"], exchange["profiles"]
            ),
        }
    comparison = "test" in exchange or "rounds" in exchange
    raw = json.dumps(exchange, indent=2).encode()
    result = evaluate_match(raw) if comparison else evaluate_run(raw)
    started = [c["started"] for c in result["checks"] if c["started"]]
    receipt = {
        "id": secrets.token_hex(12),
        "job": {"target": "comparison" if comparison else "agentproof"},
        "created": min(started)[:19] + "Z"
        if started
        else datetime.now(UTC).isoformat(timespec="seconds"),
        **result,
    }
    persist(root, receipt, {"exchange.json": raw})
    marker = root / (receipt["id"] + ".marker")
    marker.write_text(receipt["id"])
    marker.replace(root / "last-benchmark")
    return receipt


def latest(root=ROOT):
    marker = root / "last-benchmark"
    if marker.exists():
        rid = marker.read_text().strip()
        if len(rid) != 24 or not all(c in "0123456789abcdef" for c in rid):
            raise ValueError("Invalid benchmark ID")
        path = root / (rid + ".zip")
        return verify(path, key_for(root).public_key().public_bytes_raw().hex())
    return verify(SERIES, SAMPLE_KEY)
