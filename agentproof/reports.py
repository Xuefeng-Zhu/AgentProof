"""Build locally signed receipts and serve the initial, pinned sample offline."""

import json
import secrets
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from cryptography.exceptions import InvalidSignature

from proof.evidence import key_for, persist, verify
from proof.service import ROOT

from .reputation import HISTORY_LIMIT, metrics, samples, skill_key

SAMPLE = Path(__file__).resolve().parents[1] / "docs" / "agentproof.zip"
COMPARISON = SAMPLE.with_name("translation.zip")
SAMPLE_KEY = "e6f70c9c7d8eab1ddbd9868f04d1e0ccf0efbbf0f09bb67c4e44d93ffd8f0a0e"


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


def grouped_history(root, *, skill=None, addresses=None):
    records = defaultdict(list)
    for prior in verified_comparisons(root):
        key = skill_key(prior["test"])
        if skill is not None and key != skill:
            continue
        for check in prior["checks"]:
            if check["started"] and (
                addresses is None or check["address"] in addresses
            ):
                records[key, check["address"]].append(
                    {
                        "id": prior["id"],
                        "name": check["name"],
                        "created": prior["created"],
                        "samples": samples(check),
                    }
                )
    for (key, address), rows in records.items():
        rows.sort(key=lambda r: (r["created"], r["id"]), reverse=True)
        yield key, address, rows[:HISTORY_LIMIT]


def history(root, test, profiles):
    addresses = {p["address"] for p in profiles}
    return {
        addr: rows
        for _, addr, rows in grouped_history(
            root, skill=skill_key(test), addresses=addresses
        )
    }


def leaderboard(root):
    groups = defaultdict(list)
    for key, addr, rows in grouped_history(root):
        stats = metrics([point for row in rows for point in row["samples"]])
        groups[key].append(
            {"name": rows[0]["name"], "address": addr, "runs": rows, "stats": stats}
        )
    result = []
    for key, agents in groups.items():
        query, variant, _mode, source, deadline = key
        agents.sort(key=lambda a: (-a["stats"]["score"], a["address"]))
        result.append(
            {
                "query": query,
                "variant": variant,
                "source": source,
                "deadline": deadline,
                "agents": agents,
                "latest": max(a["runs"][0]["created"] for a in agents),
            }
        )
    return sorted(result, key=lambda g: g["latest"], reverse=True)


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
    return verify(COMPARISON, SAMPLE_KEY)
