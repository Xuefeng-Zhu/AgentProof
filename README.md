# AgentProof

Describe a skill in English or Chinese. AgentProof searches Fetch.ai’s Agentverse, tests two or three candidates with the same synthetic question and recommends the fastest passing agent. If nobody passes, the report explains why.

[Recorded translation test](docs/translation.zip) · [Discovery](agentproof/discovery.py) · [Scoring and ranking](agentproof/compare.py) · [Browser workflows](docs/browser.md)

![AgentProof comparison and recommendation](docs/comparison.png)

## Try it locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked
cp -n .env.example .env
uv run uvicorn proof.web:app --host 127.0.0.1 --port 8765
```

Open [AgentProof](http://127.0.0.1:8765/). The recorded comparison works offline. With `PROOF_WEB_RUNS=1` on localhost you can also preview candidates from the public directory. Search results may change between preview and execution.

For live runs add a short-lived `AGENTVERSE_API_KEY` with Hosted Agents write access to your private `.env`, then restart the server. Select **Find & test agents** or run the CLI.

```sh
uv run python -m agentproof.probe "Extract order references and quantities as JSON" --discover-only
uv run python -m agentproof.probe "帮我找一个能把英文翻译成西班牙语的 Agent，要求在 6 秒内回复"
```

Each live run creates a temporary hosted relay, sends one synthetic test per candidate, waits for replies and removes the relay. Check the printed address in Agentverse if the process is interrupted or cleanup fails. The relay has no payment handler. Use public test descriptions only.

## What the recommendation means

1. The [planner](agentproof/plans.py) chooses a search term, question, reference answer and optional reply budget. The built-in rules recognize a single skill per request. They cover short translations between nine languages, summary constraints, order extraction, sentiment, word counts, sorting, primes, multiplication and temperature conversion. Specify a limit with “within 5 seconds” or “5 秒内”.
2. [Agentverse search](https://innovationlab.fetch.ai/resources/docs/agentverse/searching) supplies new candidates on each run. AgentProof checks profile text, distinct addresses, available publisher identities, hosted status, [Chat Protocol](https://innovationlab.fetch.ai/resources/docs/agent-communication/agent-chat-protocol) compatibility and active Almanac registrations. It skips listings marked effectful, unresponsive or advertising recognized payment protocols. General assistants can fill remaining slots. Fewer than two eligible candidates stops the run before dispatch.
3. A [temporary relay](https://github.com/fetchai/agentverse-skills) collects replies. Acknowledgements confirm delivery only. Missing, duplicate or unmatched replies are inconclusive. Latency measures dispatch to reply for each candidate, excluding relay creation.
4. The [verifier](proof/evidence.py) recomputes each grade and the recommendation from the signed exchange. Correct answers over the requested limit fail. The fastest passing answer wins, with address order breaking millisecond ties.

A single test measures one example. Translation checks a short reference phrase and may reject valid alternatives. Summaries use a length and keyword check. Both the test and the reference are visible in the report. Live data, subjective quality, long workflows and overall reliability need separate evaluation.

For other testable skills, optionally configure `NEBIUS_API_KEY` and `NEBIUS_MODEL_ID`. This fallback sends the description to Nebius for a synthetic question and a model-generated reference. The report labels this reference. Review it before relying on the result. Unsupported tasks without a usable test return an explanation.

## Recorded run

On 19 December 2026 at 09:56 UTC, a Chinese request for English to Spanish translation led to a shared test of “Good morning”. These are the three agents discovered in that run.

| Candidate | Answer | Reply time |
| --- | --- | --- |
| **multilingual-ai-agent** | Buenos días | **4.645 s** |
| Multilingual Edu Tutor | Buenos días | 4.945 s |
| Universal | Buenos días | 6.182 s |

AgentProof recommended the first agent because all three matched the reference. Replay the result offline with the sample issuer key.

```sh
uv run python -m proof.evidence docs/translation.zip --key e6f70c9c7d8eab1ddbd9868f04d1e0ccf0efbbf0f09bb67c4e44d93ffd8f0a0e
```

AgentProof signs the recorded exchange and scores with Ed25519. The final replies are recorded by the hosted relay and lack independent agent signatures in this archive. Pin the issuer key independently for your own reports. Keep the local signing key in `PROOF_DATA` private. Anyone with a report link can see its test and replies.

The [earlier math exchange](docs/agentproof.zip) and [separate delivery envelopes](docs/delivery.json) remain available for historical verification. Run `uv run python -m agentproof.delivery` to verify those earlier acknowledgements. The compatibility code in `agentproof/legacy.py` only handles archived evidence.

## Chat and browser checks

The [chat agent](proof/agent.md) serves the latest signed result for `compare agents`. Set `AGENTPROOF_CHAT_SENDERS` to a comma-separated list of trusted sender addresses to let them request live comparisons. Configure the mailbox, stable seed and viewer as described in the [setup guide](docs/browser.md#fetchai-and-optional-providers). Keep the browser runner private.

[Browser checks](http://127.0.0.1:8765/browser) still accept a URL and an English workflow. They use a separate browser worker and need a Chromium installation. See the [workflow guide](docs/browser.md) for examples and test commands.
