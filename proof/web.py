import logging
import os
from pathlib import Path
from threading import BoundedSemaphore
from zipfile import BadZipFile, ZipFile

from cryptography.exceptions import InvalidSignature
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from agentproof.reports import SAMPLE, SAMPLE_KEY, latest

from .evidence import key_for, verify
from .service import ROOT, Order, check
from .workflow import Workflow, WorkflowError

HERE = Path(__file__).parent
app = FastAPI(title="AgentProof", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")
slots = BoundedSemaphore(2)


def issuer():
    ROOT.mkdir(parents=True, exist_ok=True)
    return key_for(ROOT).public_key().public_bytes_raw().hex()


def bundle(rid):
    if len(rid) != 24 or any(c not in "0123456789abcdef" for c in rid):
        raise HTTPException(404)
    path = ROOT / (rid + ".zip")
    try:
        if not path.is_file():
            sample = verify(SAMPLE, SAMPLE_KEY)
            if sample["id"] == rid:
                return SAMPLE, sample
            raise HTTPException(404)
        return path, verify(path, issuer())
    except (BadZipFile, InvalidSignature, ValueError, KeyError, OSError):
        raise HTTPException(409, "Unable to verify this evidence bundle.")


def render(request, receipt=None):
    return templates.TemplateResponse(
        request=request,
        name="agents.html"
        if receipt and receipt["job"]["target"] == "agentproof"
        else "index.html",
        context={
            "r": receipt,
            "backend": os.getenv("PROOF_BACKEND", "local"),
            "can_run": os.getenv("PROOF_WEB_RUNS", "0") == "1",
            "staging": bool(os.getenv("PROOF_STAGING_URL")),
        },
    )


@app.get("/")
def home(request: Request):
    try:
        receipt = latest(ROOT)
    except (BadZipFile, InvalidSignature, ValueError, KeyError, OSError):
        raise HTTPException(409, "Unable to verify the recorded benchmark.")
    return render(request, receipt)


@app.get("/browser")
def browser(request: Request):
    return render(request)


@app.get("/r/{rid}")
def report(request: Request, rid: str):
    return render(request, bundle(rid)[1])


@app.get("/r/{rid}/{name}")
def artifact(rid: str, name: str):
    path, receipt = bundle(rid)
    if name == "evidence.zip":
        return FileResponse(path, filename=f"proof-{rid}.zip")
    types = {
        "before.jpg": "image/jpeg",
        "after.jpg": "image/jpeg",
        "exchange.json": "application/json",
        "trace.json": "application/json",
        "form.png": "image/png",
        "receipt.json": "application/json",
        "invoice.pdf": "application/pdf",
    }
    if name not in types or (name != "receipt.json" and name not in receipt["sha256"]):
        raise HTTPException(404)
    with ZipFile(path) as z:
        return Response(
            z.read(name),
            media_type=types[name],
            headers={"Content-Disposition": "attachment"}
            if name == "invoice.pdf"
            else {},
        )


@app.get("/issuer")
def public_key():
    return Response(issuer(), media_type="text/plain")


@app.post("/runs")
def start(order: Workflow | Order):
    if os.getenv("PROOF_WEB_RUNS", "0") != "1":
        raise HTTPException(403, "Web runs disabled.")
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "Both browsers are busy. Try again shortly.")
    try:
        receipt = check(order)
        return {"url": "/r/" + receipt["id"]}
    except WorkflowError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - keep provider errors out of the HTTP response
        logging.getLogger(__name__).warning("Run incomplete (%s)", type(exc).__name__)
        raise HTTPException(
            503, "Run incomplete. Check the browser and target configuration."
        )
    finally:
        slots.release()
