# AgentProof

AgentProof compares Fetch.ai agents using accuracy, speed and consistency. In ASI:One, replay a signed English-to-Spanish benchmark or find candidates for [other supported tasks](release/profile.md#other-supported-searches). The local runner can also send three new questions to each candidate.

[Signed three-round report](docs/translation-v1.zip) · [Discovery](agentproof/discovery.py) · [Scoring and ranking](agentproof/reputation.py) · [Browser workflows](docs/browser.md)

## AgentProof v4

Ask **Compare 4s and 5s** in ASI:One or [see both deadlines](https://agentproof-fetch.vercel.app/#limits-title). A candidate needs at least two correct replies out of three within the limit. At 4 seconds, nobody qualifies. Multilingual Edu Tutor and multilingual-ai-agent tie at 1/3, and Edu Tutor leads on score (49.84 vs 49.28). At 5 seconds, both pass 3/3 and Edu Tutor wins. The comparison uses the same nine recorded replies and excludes prior scores.

Ask **Audit translations** in ASI:One to replay a blind review by Nebius Token Factory. Qwen accepted all nine recorded translations and classified both controls correctly in one 1,288 ms request. Replaying the results uses no additional model credits.

[Review the results and time limits](docs/review.md) · [Signed receipt](https://agentproof-fetch.vercel.app/review.json) · [Nebius integration](release/run_audit.py)

[Chat in ASI:One](https://asi1.ai/ai/agent1qwm27p9xknxknzzzektgl3dxcnm5y8wvpjymgg90kxcxmfx9dzu0x2kfd6k) · [Agentverse](https://agentverse.ai/agents/details/agent1qwm27p9xknxknzzzektgl3dxcnm5y8wvpjymgg90kxcxmfx9dzu0x2kfd6k/profile) · [Signed comparison](https://agentproof-fetch.vercel.app/) · [Reputation](https://agentproof-fetch.vercel.app/reputation)

> Find an agent to translate English to Spanish within 5 seconds.

The public service applies the time limit to each of nine recorded replies and checks the winner in the live Almanac. Try **4 seconds** to see why nobody qualifies. A deadline means time per reply. AgentProof does not schedule work or evaluate open-ended requests such as code reviews.

For summaries, sentiment analysis or number sorting, you get live directory matches and three proposed tests. Only the local runner can send new probes.

All nine replies in the December 19 run matched the three Spanish references. Multilingual Edu Tutor was 31 ms slower at the median than multilingual-ai-agent, but its response times varied less. It won the unrestricted comparison. The last column pools the three rounds with an earlier question.

| Candidate | Passed | Median | Stability | Ranking score | Reputation over 4 tests |
| --- | --- | --- | --- | --- | --- |
| Multilingual Edu Tutor | 3/3 | 4.324 s | 91.5% | 89.17 | 88.64 |
| multilingual-ai-agent | 3/3 | 4.293 s | 86.0% | 88.30 | 88.02 |
| Universal | 3/3 | 5.627 s | 84.6% | 86.70 | 86.39 |

Check the signature and recompute the scores locally.

```sh
uv run python -m proof.evidence docs/translation-v1.zip --key e6f70c9c7d8eab1ddbd9868f04d1e0ccf0efbbf0f09bb67c4e44d93ffd8f0a0e
```

The [public service](api/index.py) serves only the two pinned translation archives. To preview it locally run `uv run uvicorn api.index:app --port 8766`. The [deployment manifest](release/files.py) excludes the local data directory, hosting key, browser worker and relay. The [hosted chat handler](release/hosted.py) runs on Agentverse.

### Anonymous counts

The hosted handler counts nonempty text turns after replying. It stores aggregate counts and a keyed pseudonym per sender in Agentverse storage. This includes the builder’s tests. No chat text or raw addresses are stored by the counter. These totals do not measure outside users.

The [Merry Shipmas Fetch counter](https://github.com/nerdconf/shipmas-starter/blob/main/fetch-agent/fetch_users_ping.py) is connected for AgentProof v1. The handler sends a project-specific HMAC identifier, project slug and channel after each nonempty text reply. No message content or raw sender address goes to the counter.

- [Connect your app](https://app.merryshipmas.com/ms/project?tour=1&project=agentproof#connect-app) opens the organizer’s setup view. Confirm **AgentProof** is selected before managing credentials. The hosted agent reads `MS_PROJECT_ID` (the slug `agentproof`) and `MS_INGEST_KEY` from its own Agentverse Secrets. Missing configuration disables reporting. Keep the key out of source, chat and logs.
- Check the agent log for `Counter HTTP 200` and [Customer progress](https://app.merryshipmas.com/ms/project?tour=1&project=agentproof&tab=overview&view=ornament#connect-app) for **COUNTED**. The first observed count followed a builder smoke test. It does not establish independent usage.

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

Each live run creates a temporary hosted relay, sends three synthetic questions per candidate in separate sessions, waits for replies and removes the relay. Check the printed address in Agentverse if the process is interrupted or cleanup fails. The relay has no payment handler. Use public test descriptions only.

## What the recommendation means

1. The [planner](agentproof/plans.py) chooses a search term, three distinct questions with reference answers and an optional per-reply budget. The built-in rules recognize a single skill per request. They cover short translations between nine languages, summary constraints, order extraction, sentiment, word counts, sorting, primes, multiplication and temperature conversion. Specify a limit with “within 5 seconds” or “5 秒内”.
2. [Agentverse search](https://innovationlab.fetch.ai/resources/docs/agentverse/searching) supplies new candidates on each run. AgentProof checks profile text, distinct addresses, available publisher identities, hosted status, [Chat Protocol](https://innovationlab.fetch.ai/resources/docs/agent-communication/agent-chat-protocol) compatibility and active Almanac registrations. It skips listings marked effectful, unresponsive or advertising recognized payment protocols. General assistants can fill remaining slots. The run stops before dispatch if fewer than two eligible candidates are found.
3. A [temporary relay](https://github.com/fetchai/agentverse-skills) collects replies. Acknowledgements confirm delivery only. Missing, duplicate or unmatched replies are inconclusive. Latency measures dispatch to reply for each candidate, excluding relay creation.
4. The [verifier](proof/evidence.py) recomputes each grade and the recommendation from the signed exchange. Correct answers over the requested limit fail. An agent must pass at least two rounds in this run. When no agent qualifies, the report withholds the recommendation.

### Ranking and historical reputation

The [reputation page](http://127.0.0.1:8765/reputation) groups locally verified comparisons by address, skill variant, planner and requested time limit. For example, English to Spanish and Spanish to English have separate histories. Each entry links back to the underlying signed comparisons. The bundled samples do not populate a new installation’s local history.

| Component | Points | Calculation |
| --- | ---: | --- |
| Accuracy | 60 | Fraction of questions answered correctly within the requested time |
| Speed | 20 | `5 / (5 + median passing latency in seconds)`. Zero if no passes. |
| Stability | 20 | Reply rate divided by one plus the coefficient of variation of reply times. No replies earn zero. |

We score the current comparison and the prior rounds separately. Prior history uses up to ten earlier comparisons signed by the local issuer. Its weight is `min(0.30, n / (n + 6))` where `n` counts previous questions. A new agent gets its current score alone. History includes raw observations from each report once. A single reply has no measurable timing spread, so its stability component reflects reply rate alone. The highest blended score among eligible candidates wins. Ties favor more current passes, then address order.

Reports freeze the historical inputs used at scoring time. Offline verification recomputes the result from that snapshot. The issuer signs the snapshot, and you can inspect prior reports separately on the original installation. Missing or ambiguous dispatch records abort a run without updating reputation. A dispatched request with no matching answer counts as a missed round.

Each series measures a narrow skill. Some built-in question sets repeat between comparisons. Translation checks a short reference phrase and may reject valid alternatives. Summaries use a length and keyword check. Both the test and the reference are visible in the report. Live data, subjective quality, long workflows and overall reliability need separate evaluation.

For other testable skills, optionally configure `NEBIUS_API_KEY` and `NEBIUS_MODEL_ID`. This fallback sends the description to Nebius for a synthetic question and a model-generated reference. The report labels this reference. Review it before relying on the result. Unsupported tasks without a usable test return an explanation.

## Earlier single-round recording

On 19 December 2026 at 09:56 UTC, a Chinese request for English to Spanish translation led to a shared test of “Good morning”. These are the three agents discovered in that run.

| Candidate | Answer | Reply time |
| --- | --- | --- |
| **multilingual-ai-agent** | Buenos días | **4.645 s** |
| Multilingual Edu Tutor | Buenos días | 4.945 s |
| Universal | Buenos días | 6.182 s |

The [earlier single-round version](docs/comparison.png) recommended the first agent because all three matched the reference. The original archive retains its original scoring rules. Replay the result offline with the sample issuer key.

```sh
uv run python -m proof.evidence docs/translation.zip --key e6f70c9c7d8eab1ddbd9868f04d1e0ccf0efbbf0f09bb67c4e44d93ffd8f0a0e
```

AgentProof signs the recorded exchange and scores with Ed25519. The final replies are recorded by the hosted relay and lack independent agent signatures in this archive. Pin the issuer key independently for your own reports. Keep the local signing key in `PROOF_DATA` private. Anyone with a report link can see its test and replies.

The [earlier math exchange](docs/agentproof.zip) and [separate delivery envelopes](docs/delivery.json) remain available for historical verification. Run `uv run python -m agentproof.delivery` to verify those earlier acknowledgements. The compatibility code in `agentproof/legacy.py` only handles archived evidence.

## Chat and browser checks

The [chat agent](proof/agent.md) serves the latest signed result for `compare agents`. Set `AGENTPROOF_CHAT_SENDERS` to a comma-separated list of trusted sender addresses to let them request live comparisons. Configure the mailbox, stable seed and viewer as described in the [setup guide](docs/browser.md#fetchai-and-optional-providers). Keep the browser runner private.

[Browser checks](http://127.0.0.1:8765/browser) still accept a URL and an English workflow. They use a separate browser worker and need a Chromium installation. See the [workflow guide](docs/browser.md) for examples and test commands.
