import base64
import json
import os
import secrets
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from .evidence import artifacts, evaluate, persist
from .workflow import Workflow, WorkflowError, plan

load_dotenv()
ROOT = Path(os.getenv("PROOF_DATA", "data")).resolve()
WORKER = Path(__file__).with_name("worker.py")


class Order(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    target: Literal["sample", "broken", "staging"] = "sample"
    qty: int = Field(default=3, ge=1, le=99)
    price: str = Field(default="24.50", pattern=r"^(?:0|[1-9][0-9]{0,2})\.[0-9]{2}$")


def interpret(text):
    key = os.getenv("NEBIUS_API_KEY")
    if not key:
        import re

        m = re.fullmatch(
            r"(?:check |test |verify )?(sample|broken|staging)(?: invoice)?(?: (\d{1,2}) (?:at |x )?\$?(\d{1,3}\.\d\d))?[.!]?",
            text.lower().strip(),
        )
        if not m:
            raise ValueError("Unsupported command")
        return Order(target=m[1], qty=int(m[2] or 3), price=m[3] or "24.50"), None
    model = os.environ["NEBIUS_MODEL_ID"]
    start = monotonic()
    reply = httpx.post(
        "https://api.tokenfactory.nebius.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        timeout=3,
        json={
            "model": model,
            "response_format": {"type": "json_object"},
            "temperature": 0,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Parse an invoice export test into JSON with target (sample, broken or staging), qty (integer) and price (USD string with two decimals). "
                        'Default to sample, 3 and "24.50". Only select staging if explicitly requested. Return {"error":true} for other tasks or URLs.'
                    ),
                },
                {"role": "user", "content": text},
            ],
            "max_tokens": 512,
        },
    )
    reply.raise_for_status()
    order = Order.model_validate_json(reply.json()["choices"][0]["message"]["content"])
    if order.target == "staging" and "staging" not in text.lower():
        raise ValueError("Explicit staging request required")
    return order, {"model": model, "ms": round((monotonic() - start) * 1000)}


def execute(job, backend):
    args = json.dumps(job)
    generic = job["target"] == "workflow"
    worker = WORKER.with_name("browser.py") if generic else WORKER
    if backend == "local":
        env = {
            k: os.environ[k]
            for k in (
                "PATH",
                "HOME",
                "TMPDIR",
                "PLAYWRIGHT_BROWSERS_PATH",
                "BROWSER_CHANNEL",
                "PROOF_LOCAL_ORIGIN",
            )
            if k in os.environ
        }
        raw = subprocess.run(
            [sys.executable, str(worker), args],
            capture_output=True,
            timeout=19 if generic else 13,
            check=True,
            env=env,
        ).stdout
    elif backend == "luxor":
        from luxor_ai import Sandbox

        with Sandbox.create(
            snapshot_id=os.environ["LUXOR_SNAPSHOT_ID"],
            allow_inbound=False,
            allow_outbound=job["target"] in ("staging", "workflow"),
            max_duration=60,
            timeout=12,
        ) as vm:
            vm.fs.write_text(worker.name, worker.read_text())
            if generic:
                for name in ("examples.py", "network.py", "outcome.py"):
                    vm.fs.write_text(name, worker.with_name(name).read_text())
            raw = vm.exec(
                "python3",
                worker.name,
                args,
                timeout=17 if generic else 12,
                check=True,
                max_output_bytes=4000000,
            ).stdout_text
    else:
        raise ValueError("Unknown browser backend")
    payload = json.loads(raw)
    return {
        name: base64.b64decode(payload[name], validate=True) for name in artifacts(job)
    }


def check(order, planner=None, root=ROOT):
    start = monotonic()
    if isinstance(order, Workflow):
        steps, planner = plan(order)
        job = {"target": "workflow", **order.model_dump(), "steps": steps}
    else:
        job = {**order.model_dump(), "ref": "POU-" + secrets.token_hex(5).upper()}
    if job["target"] == "staging":
        url = os.environ.get("PROOF_STAGING_URL", "")
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
        ):
            raise ValueError("Configure an approved public HTTPS staging URL")
        job["url"] = url
    backend = os.getenv("PROOF_BACKEND", "local")
    try:
        files = execute(job, backend)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        if isinstance(order, Workflow):
            raise WorkflowError(
                "Could not load or finish this app in a fresh browser. Check its URL, public access and response time."
            ) from exc
        raise
    receipt = {
        "id": secrets.token_hex(12),
        "job": job,
        "backend": backend,
        "planner": planner,
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        **evaluate(files, job),
    }
    receipt["ms"] = round((monotonic() - start) * 1000)
    persist(root, receipt, files)
    return receipt
