# ProofOfUse

A browser can download an invoice successfully and still deliver the wrong total. ProofOfUse opens a clean browser, submits an order with a fresh reference, downloads the actual PDF, and checks its contents. A reviewer can reproduce the verdict from the signed files.

**Try the broken sample.** The form shows three items at $24.50 each. The PDF silently subtracts $1. The agent should report **FAIL** with $73.50 expected and $72.50 exported.

[Example evidence ZIP](docs/example.zip) · [Report screenshot](docs/report.png) · [Agent description](proof/agent.md)

![A real local check caught the wrong total in a sample export](docs/report.png)

## Run locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). The sample works without API keys.

```sh
uv sync --locked
uv run playwright install chromium
cp .env.example .env
uv run uvicorn proof.web:app --host 127.0.0.1 --port 8765
```

Open [the viewer](http://127.0.0.1:8765), select **Broken sample**, then **Run check**. Switch to **Sample app** for a passing run. Both targets start a disposable local HTTP server. If Google Chrome is installed, set `BROWSER_CHANNEL=chrome` in .env instead of downloading Chromium. For a Linux machine missing browser dependencies use `uv run playwright install --with-deps chromium`.

### Release check

```sh
uv run python -m proof sample --qty 7 --price 14.25
uv run python -m proof broken
uv run python -m proof staging
```

Exit 0 means all fields matched. Exit 1 means the downloaded file failed verification. Exit 2 means the run was inconclusive, for example if the browser timed out or staging is unconfigured. Each completed run writes JSON to stdout and an evidence ZIP to `PROOF_DATA`. Keep the ZIP as a CI artifact. Never upload the entire directory, which also stores the private signing key.

### Verify a report offline

This command checks the included sample against the public key used when it was generated. It verifies the Ed25519 signature, recomputes both file hashes and parses the invoice again. The expected output ends in **FAIL** because the evidence is authentic and the example invoice is wrong.

```sh
uv run python -m proof.evidence docs/example.zip --key e6f70c9c7d8eab1ddbd9868f04d1e0ccf0efbbf0f09bb67c4e44d93ffd8f0a0e
```

For new reports, pin the issuer's public key from a trusted source before checking the archive. A local instance serves its own hex key at `/issuer`. The ZIP contains the form screenshot, PDF, receipt JSON and detached signature. A different installation generates a different key. The signature establishes who signed the record given a trusted key. It cannot establish that the issuer is honest or prove the screenshot came from an independent website.

## Connect an actual staging build

This version supports one workflow. Set `PROOF_STAGING_URL` to an authorized HTTPS test page dedicated to synthetic invoices. It must be safe to submit repeatedly without authentication, payment, messages or production writes. The worker uses a clean context and permits only same-origin requests. Chat users cannot supply destinations.

- The page needs inputs labelled **Reference**, **Quantity** and **Unit price (USD)** and a **Download PDF** button.
- The exported file must be a single text-based PDF up to 2 MB. Each of the following labels and values appears on its own line exactly once. The reference is generated afresh for every run.

```text
Reference: POU-0000000000
Quantity: 3
Unit price: $24.50
Total: $73.50
```

The check uses extracted text and integer cents. Scanned invoices, visual layout and custom tax rules are outside this first recipe. Receiver links expose the target URL, captured screen and PDF to anyone with the link. Only use synthetic data. Keep the viewer private or add access controls and retention limits before hosting.

## Fetch.ai and optional providers

**Fetch.ai** · Set a stable private `PROOF_AGENT_SEED` and run `uv run python -m proof.agent`. Connect the resulting address to [Agentverse](https://agentverse.ai/) and configure its mailbox and discovery. The uAgent includes the Agent Chat Protocol, acknowledges incoming messages and returns the verdict, totals, timing and receipt in chat. To share reports, point `PROOF_PUBLIC_URL` at a hosted viewer using the same persistent `PROOF_DATA` directory. Keep `PROOF_WEB_RUNS=0` for a read-only viewer. The separate viewer is optional.

Try these messages in ASI:One after registration.

- `check sample invoice`
- `check broken invoice 3 at $24.50`
- `check staging invoice 5 at $12.00` when configured

**Nebius Token Factory** · Set both `NEBIUS_API_KEY` and `NEBIUS_MODEL_ID` to enable free-form parsing using an available JSON-capable open model. The agent sends the request text to Token Factory. [The parser](proof/service.py) validates the returned target, quantity and price. It records the selected model ID and request duration. The verifier decides the result locally. Without a key use the commands above. The web form and CLI already supply structured inputs.

**Luxor** · Set `PROOF_BACKEND=luxor`, `LUXOR_API_KEY` and `LUXOR_SNAPSHOT_ID`. Prepare a clean [Luxor snapshot](https://luxor.ai/docs/sandbox/chrome) with Python 3.12, Playwright and ReportLab installed for the runtime user and Chromium available to Playwright. For the locked versions, run the following inside the image before snapshotting.

```sh
python3 -m pip install playwright==1.66.1 reportlab==5.1.3
python3 -m playwright install --with-deps chromium
```

Each run requests a disposable VM, uploads only [worker.py](proof/worker.py), passes structured job arguments, retrieves the two files and releases the VM through the SDK context manager. Sample runs request no outbound network. Cloud mode requires an operator account and may incur usage charges. There is no silent fallback to local execution.

## Verification and limits

```sh
uv run ruff check proof tests
uv run ruff format --check proof tests
uv run python -m pytest -q
# With the local viewer running and web runs enabled
uv run python tests/viewer.py
```

Tests use real local browser downloads and real Agent Chat Protocol messages with a simulated transport. Nebius and Luxor use test doubles. Live Agentverse discovery, ASI:One delivery, an external staging site and cloud execution require separate validation. The handler budgets 18 seconds for an answer and returns INCONCLUSIVE on timeout. This is not a guarantee of end-to-end latency. Public use also needs rate limits and a quota for browser and model calls.
