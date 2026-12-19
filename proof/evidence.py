"""Verify invoice fields without model judgment. Sign the bytes and the verdict."""

import argparse
import base64
import hashlib
import json
import os
import re
import tempfile
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from pypdf import PdfReader

from agentproof.compare import evaluate_match
from agentproof.legacy import evaluate_run

from .outcome import inspect_trace

FILES = ("form.png", "invoice.pdf")


def artifacts(job):
    if job["target"] in {"agentproof", "comparison"}:
        return ("exchange.json",)
    if job["target"] == "workflow":
        return ("before.jpg", "after.jpg", "trace.json")
    return FILES


def evaluate(files, job):
    if job["target"] == "comparison":
        return evaluate_match(files["exchange.json"])
    if job["target"] == "agentproof":
        return evaluate_run(files["exchange.json"])
    if job["target"] == "workflow":
        return inspect_trace(files["trace.json"], job)
    return inspect_pdf(files["invoice.pdf"], job)


def inspect_pdf(raw, job):
    cents = int(job["price"].replace(".", "")) * job["qty"]
    expected = {
        "Reference": job["ref"],
        "Quantity": str(job["qty"]),
        "Unit price": "$" + job["price"],
        "Total": f"${cents // 100}.{cents % 100:02}",
    }
    try:
        reader = PdfReader(BytesIO(raw), strict=True)
        if len(reader.pages) != 1:
            raise ValueError("Expected one page")
        text = reader.pages[0].extract_text()
    except Exception:  # noqa: BLE001 - a parser error cannot count as a valid invoice
        return {
            "verdict": "FAIL",
            "reason": "Unreadable PDF or unexpected page count",
            "checks": [],
        }
    checks = []
    for field, want in expected.items():
        values = re.findall(
            rf"^{re.escape(field)}:[ \t]*([^\r\n]*)", text, re.MULTILINE
        )
        got = values[0].strip() if len(values) == 1 else "Missing or ambiguous"
        checks.append(
            {"field": field, "expected": want, "actual": got[:100], "ok": got == want}
        )
    bad = [c["field"] for c in checks if not c["ok"]]
    return {
        "verdict": "FAIL" if bad else "PASS",
        "reason": "Mismatch in " + ", ".join(bad) if bad else "All four fields match",
        "checks": checks,
    }


def key_for(root):
    path = root / "signing.key"
    if not path.exists():
        key = Ed25519PrivateKey.generate()
        with tempfile.NamedTemporaryFile(dir=root) as tmp:
            tmp.write(key.private_bytes_raw())
            tmp.flush()
            try:
                os.link(tmp.name, path)
            except FileExistsError:
                pass
    return Ed25519PrivateKey.from_private_bytes(path.read_bytes())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def persist(root, receipt, files):
    root.mkdir(parents=True, exist_ok=True)
    key = key_for(root)
    receipt["sha256"] = {k: digest(files[k]) for k in artifacts(receipt["job"])}
    receipt["issuer"] = key.public_key().public_bytes_raw().hex()
    body = json.dumps(receipt, indent=2, sort_keys=True).encode()
    path = root / (receipt["id"] + ".zip")
    with path.with_suffix(".tmp").open("xb") as fh, ZipFile(fh, "w") as z:
        z.writestr("receipt.json", body)
        z.writestr("signature.txt", base64.b64encode(key.sign(body)))
        for k in artifacts(receipt["job"]):
            z.writestr(k, files[k])
    path.with_suffix(".tmp").replace(path)


def verify(path, trusted_key):
    with ZipFile(path) as z:
        body = z.read("receipt.json")
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(trusted_key)).verify(
            base64.b64decode(z.read("signature.txt"), validate=True), body
        )
        data = json.loads(body)
        files = {k: z.read(k) for k in artifacts(data["job"])}
        if data["issuer"] != trusted_key or any(
            digest(v) != data["sha256"][k] for k, v in files.items()
        ):
            raise ValueError("Evidence changed")
        outcome = evaluate(files, data["job"])
        if any(data[k] != v for k, v in outcome.items()):
            raise ValueError("Cannot reproduce verdict")
        return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("--key", required=True, help="Trusted issuer public key (hex)")
    args = parser.parse_args()
    data = verify(args.archive, args.key)
    print(f"Signature, files and verdict verified: {data['id']} {data['verdict']}")
