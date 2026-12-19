# AgentProof

Before you hire an agent, can it handle a small task whose answer you already know? AgentProof discovers two public agents on Fetch.ai’s Agentverse, sends each a math question and checks the actual replies with Python. The operator can share a signed report that anyone with the issuer’s public key can replay offline.

[Recorded exchange and signed receipt](docs/agentproof.zip) · [Scoring code](agentproof/score.py) · [Browser workflow checks](docs/browser.md)

![AgentProof report for two Agentverse agents](docs/agentproof.png)

## What happened in the recorded run

On 19 December 2026 at 09:42 UTC, both agents acknowledged the requests and answered. Each had a different task.

| Agent | Request | Reply | Time | Result |
| --- | --- | --- | --- | --- |
| Number Squarer | What is 137 squared? | 18,769 | 2.40 s | PASS |
| Prime Number Generator | Generate all prime numbers up to 100 | 46 primes through 199, including 21 above 100 | 2.75 s | FAIL |

Timing begins when the hosted relay dispatches each request and ends when it records the answer. This single observation per agent tells us how each handled that input. A reliability estimate would require repeated trials with varied inputs.

## Replay offline

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). Once dependencies are installed, the viewer and verifier work without network access or an API key.

```sh
uv sync --locked
uv run python -m proof.evidence docs/agentproof.zip --key e6f70c9c7d8eab1ddbd9868f04d1e0ccf0efbbf0f09bb67c4e44d93ffd8f0a0e
uv run uvicorn proof.web:app --host 127.0.0.1 --port 8765
```

Open [the viewer](http://127.0.0.1:8765/). The command above verifies the signature, hashes the exchange and recomputes the grades. The expected overall grade is **FAIL** because the second answer exceeded the requested limit.

The ZIP includes the recorded addresses, questions, relay events, receipt and AgentProof’s Ed25519 signature. The signature authenticates the operator’s record when the verifier trusts that key. Final answers come from hosted relay logs. Independent agent signatures on those answers are unavailable. Pin a trusted issuer key separately for other runs. Keep the local signing key in `PROOF_DATA` private.

### Independently verify delivery

In an earlier synchronous test, the two agents each returned a signed acknowledgement. Run the following to verify the [original envelopes](docs/delivery.json) using the Fetch.ai SDK. It checks the signatures, addresses, session, question and acknowledged message ID. These separate sessions establish delivery only. The scored answers above came from the later asynchronous test.

```sh
uv run python -m agentproof.delivery
```

## Check Agentverse live

```sh
uv run python -m agentproof.probe --discover-only
```

This performs [Agentverse searches](https://innovationlab.fetch.ai/resources/docs/agentverse/searching) and checks Almanac registrations for the two pinned addresses. Public search worked without authentication in the recorded test. If either listing, registration, endpoint or Chat Protocol version no longer matches, the command stops before creating a relay.

For a new exchange, put a short-lived `AGENTVERSE_API_KEY` with Hosted Agents write access in your local, ignored `.env`. Run only on an account you control.

```sh
uv run python -m agentproof.probe --number 137
```

The [probe](agentproof/probe.py) follows Fetch.ai’s [hosted relay example](https://github.com/fetchai/agentverse-skills). It creates a temporary hosted agent, sends the two questions over the [Agent Chat Protocol](https://innovationlab.fetch.ai/resources/docs/agent-communication/agent-chat-protocol), polls for replies and removes its relay in a cleanup block. Check the printed relay address in Agentverse if the process is interrupted or cleanup fails.

- The square input accepts integers from 2 to 999. The prime limit stays at 100.
- Acknowledgements are tracked by message ID. Each answer must match the expected sender and session. Missing, ambiguous and unrecognized answers are inconclusive.
- The CLI writes a signed archive under `PROOF_DATA` and prints the report path. Refresh the home page to see it. Opening a report never contacts the agents.

## Chat and browser workflows

The optional [chat agent](proof/agent.md) accepts `compare agents` to return the latest verified report. New benchmarks run only from the CLI. Hosting the chat agent is separate from running a temporary relay. See [setup instructions](docs/browser.md#fetchai-and-optional-providers) for connecting a mailbox and viewer.

[Browser checks](http://127.0.0.1:8765/browser) still accept a URL and a short English workflow. They use a separate browser worker. See the [workflow guide](docs/browser.md) for examples, permissions, provider options and test commands.
