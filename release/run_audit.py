"""Run each provider explicitly. Never contact providers when serving a public replay."""

import argparse
import base64
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv

from agentproof.audit import (
    GUEST,
    MODEL,
    canonical,
    review_input,
    reviewed,
    thresholds,
    verify_audit,
)
from agentproof.catalog import SAMPLE_KEY, SERIES
from proof.evidence import digest, key_for, verify

ROOT = SERIES.parents[1] / "data"
NEBIUS = "https://api.tokenfactory.nebius.com/v1/chat/completions"


def now():
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def elapsed(start):
    return max(1, round((time.monotonic() - start) * 1000))


def infer(record):
    messages = review_input(record)
    start_at = now()
    start = time.monotonic()
    response = httpx.post(
        NEBIUS,
        headers={"Authorization": "Bearer " + os.environ["AGENTPROOF_REVIEW_KEY"]},
        json={
            "model": MODEL,
            "messages": messages,
            "temperature": 0,
            "max_tokens": 220,
            "response_format": {"type": "json_object"},
        },
        timeout=35,
    )
    latency = elapsed(start)
    response.raise_for_status()
    result = response.json()
    choice = result["choices"][0]
    if result["model"] != MODEL or choice["finish_reason"] != "stop":
        raise ValueError("Wrong model or incomplete response")
    labels = json.loads(choice["message"]["content"])
    reviewed(record, labels)
    return {
        "model": result["model"],
        "started": start_at,
        "elapsed_ms": latency,
        "input_tokens": result["usage"]["prompt_tokens"],
        "output_tokens": result["usage"]["completion_tokens"],
        "request_id_sha256": digest(result["id"].encode()),
        "input_sha256": digest(canonical(messages)),
        "labels": labels,
    }


def execute(rows):
    from luxor_ai import Sandbox

    start_at = now()
    start = time.monotonic()
    with Sandbox.create(
        api_key=os.environ["LUXOR_API_KEY"],
        name="agentproof-deadlines",
        allow_inbound=False,
        allow_outbound=False,
        max_duration=60,
        timeout=40,
        disable_storage_defaults=True,
        disable_tailnet=True,
    ) as vm:
        sid = digest(vm.id.encode())
        script = GUEST.read_bytes()
        result = vm.exec(
            "python3",
            "-I",
            "-c",
            script.decode(),
            input=canonical(rows),
            timeout=12,
            check=True,
            max_output_bytes=8192,
        )
        if not result.ok or result.stdout_truncated:
            raise ValueError("Incomplete guest execution")
        output = json.loads(result.stdout)
        if output != thresholds(rows):
            raise ValueError("Local replay disagrees with guest")
    return {
        "started": start_at,
        "session_id_sha256": sid,
        "guest_sha256": digest(script),
        "input_sha256": digest(canonical(rows)),
        "elapsed_ms": elapsed(start),
        "exec_ms": result.duration_ms,
        "exit_code": result.exit_code,
        "terminated": True,
        "results": output,
    }


def save(report, record, key, path):
    signature = base64.b64encode(key.sign(canonical(report))).decode()
    raw = json.dumps(
        {"report": report, "signature": signature}, indent=2, ensure_ascii=False
    )
    temp = path.with_suffix(".tmp")
    temp.write_text(raw + "\n", encoding="utf-8")
    verify_audit(temp, record)
    temp.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=["nebius", "luxor", "verify"])
    parser.add_argument("--path", type=Path, default=ROOT / "review.json")
    args = parser.parse_args()
    record = verify(SERIES, SAMPLE_KEY)
    if args.step == "verify":
        checked = verify_audit(args.path, record)
        print(
            "Signature and benchmark verified. Providers:",
            ", ".join(k for k in ["nebius", "luxor"] if k in checked),
        )
        return
    load_dotenv(ROOT.parent / ".env", interpolate=False)
    if not (ROOT / "signing.key").exists():
        raise SystemExit("The pinned benchmark issuer is required to publish a review.")
    key = key_for(ROOT)
    if key.public_key().public_bytes_raw().hex() != SAMPLE_KEY:
        raise SystemExit("Wrong issuer")
    env_key = "AGENTPROOF_REVIEW_KEY" if args.step == "nebius" else "LUXOR_API_KEY"
    if not os.getenv(env_key):
        raise SystemExit("Missing " + env_key)
    if args.step == "nebius":
        if args.path.exists():
            raise SystemExit("Report exists. Choose a fresh --path.")
        report = {
            "benchmark": record["id"],
            "archive_sha256": digest(SERIES.read_bytes()),
            "nebius": infer(record),
        }
    else:
        report = verify_audit(args.path, record)
        if "luxor" in report:
            raise SystemExit("Luxor already recorded")
        report["luxor"] = execute(reviewed(record, report["nebius"]["labels"]))
    save(report, record, key, args.path)
    print(json.dumps(report[args.step], indent=2))


if __name__ == "__main__":
    try:
        main()
    except httpx.HTTPStatusError as err:
        raise SystemExit(f"Provider HTTP {err.response.status_code}") from None
    except Exception as err:  # noqa: BLE001 - redact provider errors at the CLI boundary
        raise SystemExit("Audit failed: " + type(err).__name__) from None
