# Browser checks

Give AgentProof an app URL and a short workflow in everyday English. It opens a clean browser, finds controls by their visible names and checks the requested outcome. Get a verdict in chat, a web report or structured output for CI.

[Sample workflow evidence](workflow.zip) · [Invoice evidence](example.zip) · [Agent description](../proof/agent.md)

![URL and workflow form](workflows.png)

## Run locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). No API key is needed for the examples.

```sh
uv sync --locked
uv run playwright install chromium
cp -n .env.example .env
uv run uvicorn proof.web:app --host 127.0.0.1 --port 8765
```

Open [browser viewer](http://127.0.0.1:8765/browser). Choose **Task list**, **Shopping cart** or **Failed check**, then select **Run workflow**. The demo URLs under `demo.proofofuse.test` are served in memory to the browser worker. For your own test, replace the URL and workflow with those of an app you have permission to test. The controls run live. Use synthetic data and a disposable test environment.

For installed Google Chrome, set `BROWSER_CHANNEL=chrome` in .env and skip the Chromium install. On Linux, `uv run playwright install --with-deps chromium` also installs system dependencies.

## Write a workflow

Use the labels shown in the app. Quote names containing punctuation or words like “then”. Finish with something a reviewer could check. These examples illustrate the built-in English parser.

| Goal | Description |
| --- | --- |
| Task list | Add a task called "Water basil" and verify it appears in the list. |
| Form | Type "River" into "Text input", click "Submit", then confirm "Received!" appears. |
| Search | Search for "notebook" and verify the results include "Field notebook". |
| Navigation | Click "Pricing", then verify the URL contains "/pricing" and confirm the title contains "Plans". |
| Settings | Check the "Show tips" checkbox, then verify "Getting started" is visible. |
| Dropdown | Select "Large" from "Size", click "Add to cart", then verify "Large notebook added". |
| Keyboard | Enter "Review launch" in "What needs to be done?", press Enter, then verify "Review launch" is visible. |
| Export | Click "Export", then verify the downloaded file contains "orders.csv". |

The planner allows up to 12 actions and assertions. Text, URL, title and filename checks use case-insensitive substring matching. A download check verifies completion and the filename, not file contents. Use `verify the field Name is River` for an exact input-value check or `verify "Loading" is absent` for a visibility check. A simple add-task request uses the task text as its expected result. If a request is ambiguous, supply the field, button and expected text explicitly.

### CLI and API

```sh
uv run python -m proof --url https://demo.proofofuse.test/tasks \
  --workflow 'Add a task called "Review launch" and verify it appears.'

curl -s http://127.0.0.1:8765/runs -H 'Content-Type: application/json' \
  -d '{"url":"https://demo.proofofuse.test/shop","workflow":"Click Add to cart, then verify Pocket notebook added."}'
```

The API returns a relative report URL. Web runs require `PROOF_WEB_RUNS=1`. Keep that setting off on a publicly accessible evidence viewer.

- **PASS** (exit 0) means all steps completed and the assertions matched.
- **FAIL** (exit 1) identifies the first unmet assertion.
- **INCONCLUSIVE** (exit 2) covers missing or ambiguous controls, unsupported actions and execution errors. If a page never loads or no plan can be made, no report is issued.

## Verify the evidence

Each completed workflow produces a ZIP with before and after JPEG screenshots, a JSON step log, a receipt and a detached Ed25519 signature. The verifier checks both the signature and file hashes, then recomputes the verdict from the signed plan and recorded observations. Verification does not rerun the live website. A signature authenticates the issuer's record given a trusted key. It cannot independently prove what a third-party website served.

```sh
uv run python -m proof.evidence docs/workflow.zip --key e6f70c9c7d8eab1ddbd9868f04d1e0ccf0efbbf0f09bb67c4e44d93ffd8f0a0e
uv run python -m proof.evidence docs/example.zip --key e6f70c9c7d8eab1ddbd9868f04d1e0ccf0efbbf0f09bb67c4e44d93ffd8f0a0e
```

The included workflow passes. The invoice example verifies correctly and records a failed invoice check. For your own reports, pin a trusted public key from the issuer. Each instance generates its own key and exposes the public part at `/issuer`. Archive only the ZIP files. The private key is stored separately in `PROOF_DATA`.

## Fetch.ai and optional providers

**Fetch.ai** · Set a stable private `PROOF_AGENT_SEED`, run `uv run python -m proof.agent`, then connect the resulting address to [Agentverse](https://agentverse.ai/) and configure mailbox and discovery. The agent implements the Agent Chat Protocol. Try this message inside ASI:One.

> https://demo.proofofuse.test/shop Select Large from Size, click Add to cart, then verify "Large notebook added".

The result includes the observed steps in chat. To link the evidence, set `PROOF_PUBLIC_URL` to a hosted viewer sharing the agent's persistent `PROOF_DATA` directory.

**Nebius Token Factory** · Set both `NEBIUS_API_KEY` and `NEBIUS_MODEL_ID` for a JSON-capable model. When the local parser cannot translate a workflow, the [planner](../proof/workflow.py) sends the description to the model and validates its structured plan. The worker runs only defined operations. The model does not receive the browser screenshots or decide the verdict. The receipt records model ID and parsing time for model-assisted runs.

**Luxor** · Set `PROOF_BACKEND=luxor`, `LUXOR_API_KEY` and `LUXOR_SNAPSHOT_ID`. Prepare a clean [Luxor snapshot](https://luxor.ai/docs/sandbox/chrome) with Python 3.12 and these dependencies available to the runtime user.

```sh
python3 -m pip install playwright==1.66.1 reportlab==5.1.3 'httpcore>=1.0.7,<2'
python3 -m playwright install --with-deps chromium
```

Each run requests a disposable VM, uploads the worker and its helpers, retrieves the files and closes the VM through the SDK context manager. Cloud usage may incur charges. There is no silent fallback to local execution.

## PDF invoice checks

The specialized invoice recipe remains available from **Invoice PDF checks** or via `uv run python -m proof sample`, `uv run python -m proof broken` and `uv run python -m proof staging`. Chat accepts `check sample invoice` and `check broken invoice 3 at $24.50`. The broken sample shows $73.50 on screen and exports $72.50. The verifier checks the unique reference, quantity, unit price and total against the extracted PDF text.

To connect this specific recipe, set `PROOF_STAGING_URL` to an authorized HTTPS page with fields labelled **Reference**, **Quantity** and **Unit price (USD)** plus a **Download PDF** button. Use a one-page text PDF up to 2 MB with one line each for `Reference: POU-0000000000`, `Quantity: 3`, `Unit price: $24.50` and `Total: $73.50`, populated from the order. The reference changes every run. Generic URL workflows need no invoice fields or staging configuration.

## Boundaries and tests

The generic worker supports short, single-tab HTTP(S) workflows on ports 80 and 443. It checks public DNS results at connection time, uses a fresh profile and restricts POST requests to the starting origin. GET, HEAD and OPTIONS requests can reach public dependencies. Private networks are blocked. On a private workstation only, set `PROOF_LOCAL_ORIGIN` to one exact loopback origin such as `http://127.0.0.1:3000` for same-origin local testing. This setting is not for shared agents or Luxor.

Use only authorized test environments. Live interactions can trigger writes. Avoid secrets, sensitive data and real transactions. Anyone with a receipt link can access its URL, test instructions and screenshots. Add isolation, authentication, quotas and retention controls before exposing the runner to untrusted callers. Login flows, CAPTCHAs, popups, embedded frames, WebSockets, service workers and complex multi-origin apps are outside the supported scope. The chat handler budgets 18 seconds to respond. Slow pages may time out.

```sh
uv run ruff check agentproof proof tests
uv run ruff format --check agentproof proof tests
uv run python -m pytest -q
# With the local viewer running and web runs enabled
uv run python tests/viewer.py
```

The suite exercises local browser interactions, PDF downloads, signed archives and chat logic. Agent transport, Nebius and Luxor use test doubles. Live provider connections require separate verification.
