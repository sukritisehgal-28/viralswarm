# Low-token parallel orchestration for a viral-creator GTM pipeline (late 2026)

## When do multi-agent systems beat a single agent or plain workflow, and what is the token multiplier?

### Takeaway
Multi-agent setups win on wide, independent, high-value work that overflows one context window. They lose on sequential or tightly dependent work, and they cost roughly 1.6x to 6x a single agent's tokens in the largest controlled study (about 15x a chat in Anthropic's own data). This pipeline is mostly a known sequence of steps, so the evidence favours a code-driven workflow that fans out in parallel, with an LLM loop only at "identify the person".

### Cited Findings

**Token multipliers**

| Comparison | Token multiplier | Who measured it |
|---|---|---|
| Agent vs chat | about 4x | Vendor (Anthropic), June 2025 — [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system) |
| Multi-agent vs chat | about 15x | Vendor (Anthropic), June 2025 — [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system) |
| Independent agents vs single agent | +58% | Academic, 260 configurations — [Kim et al.](https://arxiv.org/html/2512.08296v3) |
| Decentralised vs single agent | +263% | Academic — [Kim et al.](https://arxiv.org/html/2512.08296v3) |
| Centralised (orchestrator) vs single agent | +285% | Academic — [Kim et al.](https://arxiv.org/html/2512.08296v3) |
| Hybrid vs single agent | +515% | Academic — [Kim et al.](https://arxiv.org/html/2512.08296v3) |
| Six multi-agent workflows on ten benchmarks, GPT-4.1 | 0.33x to 4.34x of the single-agent baseline | Academic — [BenchAgent](https://arxiv.org/html/2606.05670v2) |

**When multi-agent wins**
- Anthropic's multi-agent researcher (Opus 4 lead, Sonnet 4 subagents) beat single-agent Opus 4 by 90.2% on an internal eval, and parallelism cut research time by up to 90%. Vendor claim. — [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)
- In that work, token usage alone explained 80% of the performance variance on BrowseComp. Much of the "multi-agent gain" is therefore extra spend. — [Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)
- Independent study: centralised coordination was +80.8% on decomposable financial analysis, while every multi-agent design was worse on sequential planning (-39.1% to -70.0%). — [Kim et al.](https://arxiv.org/html/2512.08296v3)
- Anthropic's 2026 cost guide found delegation came out ahead in only two situations: routine work with a long cost tail, and work larger than one context window. Otherwise the orchestrator's model alone at lower effort won every case measured (on earlier models). Vendor data. — [Claude docs](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)

**When it loses, and how it fails**
- With equal thinking-token budgets, single agents matched or beat multi-agent systems on multi-hop reasoning. At a 1,000-token budget the average was 0.418 for the single agent, 0.379 sequential and 0.388 debate. Multi-agent became competitive only when the context was heavily corrupted. — [Tran & Kiela, Stanford](https://arxiv.org/html/2604.02460v1)
- Error amplification versus a single agent: 17.2x for independent agents, 4.4x with a central orchestrator. Returns diminish once the single agent already scores above about 45%. — [Kim et al.](https://arxiv.org/html/2512.08296v3)
- MAST annotated 1,600+ traces across 7 frameworks and found 14 failure modes. — [Cemri et al.](https://arxiv.org/abs/2503.13657)
- MAST reports failure rates of 41% to 86.7% across open-source systems. About 44% of failures were system design, 32% inter-agent misalignment and 24% verification. The top mode was step repetition (15.7%). — [Cemri et al., full text](https://arxiv.org/html/2503.13657v3)
- In MAST, adding a high-level verification step gave the largest reported improvement (+15.6% task success on ChatDev). — [Cemri et al., full text](https://arxiv.org/html/2503.13657v3)
- In BenchAgent, only one of six multi-agent configurations beat the single agent on pooled accuracy (+3.05 points for 1.27x tokens). — [BenchAgent](https://arxiv.org/html/2606.05670v2)

**Workflow vs agent**
- Anthropic defines workflows as LLMs and tools run through predefined code paths, and agents as LLMs directing their own process. It advises the simplest solution first, and agents only where the number of steps cannot be predicted. — [Anthropic](https://www.anthropic.com/engineering/building-effective-agents)
- OpenAI's SDK docs say orchestrating via code is more deterministic and predictable in speed, cost and performance, and suggest `asyncio.gather` for parallel agents. — [OpenAI Agents SDK](https://github.com/openai/openai-agents-python/blob/main/docs/multi_agent.md)

### Inferences
- The "swarm" can be real and visible without being LLM-heavy: many parallel workers, of which most are plain code.
- Only identification has an unpredictable number of steps, so it is the only stage that justifies an agent loop. Cap its turns.
- Verification deserves tokens. MAST's best intervention was a check step, so keep a cheap judge after drafting.

### Gaps
- No study found on GTM or outreach pipelines specifically. All evidence is from research, coding, planning and reasoning benchmarks.
- Kim et al., BenchAgent, Tran & Kiela and MAST were read through a page-extraction tool that covered the first ~100,000 characters of each, so appendices were not checked.

## Which steps need an LLM, and which should be code, local embeddings or small local models?

### Takeaway
Of the 13 steps below, about five need a hosted LLM: triage of ambiguous clusters, extracting the person from messy evidence, drafting, classifying replies, and wording a negotiation reply. Detection, dedupe, clustering, scoring, enrichment, budget maths, sending and CRM sync should be code or local models.

### Cited Findings
- Fine-tuned BERT-family encoders matched or beat zero- and few-shot GPT-4o and Claude Sonnet 4.5 on three of four classification benchmarks, at one to two orders of magnitude lower cost. On AG News, RoBERTa scored 94.63 F1 at about $10 per million requests, versus 91.35 at about $441 for zero-shot Claude. Independent, single author. — [Valdes Gonzalez, Feb 2026](https://arxiv.org/html/2602.06370)
- LLMs did win on IMDB sentiment in the same study (96.48 vs 94.84). — [Valdes Gonzalez](https://arxiv.org/html/2602.06370)
- A detector linked 18.9% of 200,000 English CC-News articles to a near-copy at another outlet. The authors call this a lower bound. — [Copies Are Not Confirmations, Nov 2026](https://arxiv.org/abs/2611.09203)
- In that paper, showing three identical reprints instead of one raised an LLM judge's acceptance of false claims from 0.06 to 0.71 (Llama 3.2) and 0.21 to 0.90 (phi4). Deduplication is therefore a quality control as well as a cost control. — [Copies Are Not Confirmations](https://arxiv.org/abs/2611.09203)
- Pasting a 1,862-row table into the prompt (about 91,000 tokens) got 7 of 25 aggregate questions right for $5.01. Letting the model query it with code got 25 of 25 for $0.40. Vendor data. — [Claude docs](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)
- Claude Haiku 5.5 is documented as the model for high-volume classification, extraction and routing. — [Claude models overview](https://platform.claude.com/docs/en/models/overview)

### Inferences

| Step | Recommended engine | Why |
|---|---|---|
| Poll sources in parallel | Code (async fetchers) | Pure I/O |
| Exact dedupe (URL, hash) | Code | Deterministic |
| Near-dedupe and clustering | MinHash plus local embeddings | No tokens; protects the "mentions" count from reprints |
| Velocity and spread score | Code (SQL) | Arithmetic; LLMs are poor at it |
| Triage: "is this a person or animal we could work with?" | Haiku 5.5, one structured call | Ambiguous language; swap for a local classifier once ~hundreds of labels exist |
| Identify the person | Code lookups first, Haiku extracts, Sonnet on low confidence | The one variable-length step |
| Enrichment waterfall | Code calling provider APIs | Deterministic order; Haiku only to reconcile conflicts |
| Safety gate (minors, private people, tragedy) | Rules plus a Haiku field, then human | High cost of error |
| Draft outreach | Sonnet 5.6 | Writing quality is visible to the recipient |
| Draft check | Code lint plus Haiku judge | Cheap verification |
| Reply classification | Haiku 5.5 | Closed label set |
| Bid evaluation and counter-offer amount | Code | A hard budget must not depend on a model |
| Wording the counter-offer | Sonnet 5.6, then human approval | Language only; the number is injected by code |
| CRM sync, scheduling | Code | Deterministic |

- Count distinct sources per cluster, not raw articles, when scoring virality.
- For a personal project, a local fine-tuned classifier saves almost no money at Haiku 5.5 prices (see the worked estimate). Its value is latency.

### Gaps
- No measured embedding throughput for this Mac. The machine reports an Apple M5 with 24 GB RAM, so a small sentence-transformers model should be workable, but that was not tested.
- No published near-duplicate rate was found for social posts or short video, only for news.

## Current Claude pricing and cost-cutting features

### Takeaway
Haiku 5.5 is 20x cheaper than Sonnet 5.6 and 40x cheaper than Opus 5.6, so model routing is the largest dollar lever. Caching is the largest lever inside agent loops but is worth almost nothing for short one-shot calls. Batch is 50% off and stacks with caching.

### Cited Findings

**Prices per million tokens (official docs, read 29 Dec 2026)** — [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)

| Model (API ID) | Input | Output | 5-min cache write | 1-hour cache write | Cache read | Batch in / out |
|---|---|---|---|---|---|---|
| Haiku 5.5 (`claude-haiku-5-5`), prompts up to 100k tokens | $0.10 | $0.50 | $0.125 | $0.20 | $0.01 | $0.05 / $0.25 |
| Haiku 5.5, prompts over 100k tokens | $0.50 | $2.50 | $0.625 | $1.00 | $0.05 | $0.25 / $1.25 |
| Sonnet 5.6 (`claude-sonnet-5-6`) | $2 | $10 | $2.50 | $4 | $0.10 | $1 / $5 |
| Opus 5.6 (`claude-opus-5-6`) | $4 | $20 | $5 | $8 | $0.20 | $2 / $10 |

- Model IDs are from the [models overview](https://platform.claude.com/docs/en/models/overview).
- Claude 4.7 and later models use a tokenizer that yields about 30% more tokens for the same text, so older token estimates run low. — [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Web search costs $10 per 1,000 searches plus tokens. Web fetch has no fee beyond tokens, and an average 10 kB page is about 2,500 tokens. — [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)

**Prompt caching**
- Writes cost 1.25x input (5-minute) or 2x (1-hour). Reads cost 0.1x on Haiku 5.5 and 0.05x on Sonnet 5.6 and Opus 5.6. The 5-minute cache pays back after one read, the 1-hour cache after two. — [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- The minimum cacheable prompt is 512 tokens on Haiku 5.5, Sonnet 5.6 and Opus 5.6. Shorter prompts are silently not cached. Up to 4 breakpoints are allowed, with a 20-block lookback. — [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- A cache entry becomes available only after the first response starts. For parallel fan-out, send one request first (or pre-warm with `max_tokens: 0`), then release the rest. — [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- Changing effort, or the structured-output schema, can invalidate the cache. — [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching); [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
- Vendor measurement: caching cut a research agent's cost by a factor of 4.8 to 7.2, and a small triage agent's by 83% to 86%. — [Claude docs](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)

**Batch API**
- 50% off input and output, and it combines with caching discounts. — [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Up to 100,000 requests or 256 MB per batch. Most finish within 1 hour, but the limit is 24 hours. Cache hits inside batches are best-effort, typically 30% to 98%; the docs suggest the 1-hour cache. — [Batch processing](https://platform.claude.com/docs/en/build-with-claude/batch-processing)

**Structured outputs, counting, effort**
- Structured outputs (`output_config.format` with a JSON schema) work on all current models and in batches. The Python SDK accepts a Pydantic model through `messages.parse()`. They add a small system prompt to the input. A refusal or token limit can still end a response early, so check the stop reason. — [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
- Token counting is free, rate-limited separately, and returns an estimate that ignores caching. — [Token counting](https://platform.claude.com/docs/en/build-with-claude/token-counting)
- Effort defaults to `medium` on Haiku 5.5, Sonnet 5.6 and Opus 5.6. Thinking cannot be switched off on Sonnet 5.6 or Opus 5.6. On Haiku 5.5 it can be disabled at `high` effort or below. Thinking bills as output. — [Effort](https://platform.claude.com/docs/en/build-with-claude/effort)
- `low` is the documented setting for simple, high-volume requests on Haiku 5.5. — [Effort](https://platform.claude.com/docs/en/build-with-claude/effort)
- Lowering `max_tokens` does not make the model economise. Truncated turns are still billed. — [Claude docs](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)
- Vendor test: asking for shorter answers cut cost about 13%, with no measured quality loss. A six-section memo format cost $1.40 per run against $0.57 for a two-line format. — [Claude docs](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)

**Tool search and programmatic tool calling**
- Tool search typically cuts tool-definition tokens by over 85%. It is advised for 10+ tools or over 10k tokens of definitions, not for small tool sets. Vendor claim. — [Tool search](https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-search-tool)
- Programmatic tool calling used 24% fewer input tokens on search benchmarks and about 38% fewer billed input tokens on a 75-tool benchmark. On sequential one- or two-call turns it cost about 8% more. Vendor data. — [Programmatic tool calling](https://platform.claude.com/docs/en/agents-and-tools/tool-use/programmatic-tool-calling)

**Paying for it**
- The API has no free tier, and the minimum credit purchase is $5. — [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Claude Max plans include $100 of API credits a month and Ultra $200. Pro is not eligible. The credits cover the API and the Agent SDK, not Claude Code. — [API credits](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers)

### Inferences
- Order of dollar impact for this pipeline: (1) do not send it to a model, (2) route to Haiku 5.5, (3) keep records short, (4) cache any loop, (5) batch evals and backfills.
- Do not batch the live path. Viral moments decay, a batch can take up to 24 hours, and the saving on the gated design is at most about $0.10 a day.
- Keep Haiku prompts under 100,000 tokens. Above that every token costs 5x.
- With fewer than 10 tools per stage, tool search and programmatic tool calling are not needed. Considered and rejected.

### Gaps
- Most of Anthropic's measured savings are on the 5.5 generation or earlier. No equivalent table was found for Sonnet 5.6 or Opus 5.6.
- Only selected sections of the long "Optimizing for cost and intelligence" page were read (caching, trimming, batch, model choice, effort, budgets, multi-model, measurement). The upgrade, prompt-audit and elapsed-time sections were not.

## Which orchestrator fits: durable execution, fan-out, human pauses, observability, self-hosting?

### Takeaway
LangGraph with a Postgres checkpointer is the best single fit: native parallel fan-out, indefinite human pauses, MIT licence, and it runs in one Python process. Put n8n at the edges (Slack approvals, CRM hooks). Temporal is the strongest on durability but heavier. No framework saves tokens by itself.

### Cited Findings

Versions, licences and stars were read from PyPI and the GitHub API on 29-30 Dec 2026. All the Python packages below install on 3.13 by their declared version range. Cells marked † are general knowledge, not confirmed on the cited page.

| Option | Durable execution | Parallel fan-out | Human pause | Observability | Free self-host | Sources |
|---|---|---|---|---|---|---|
| **LangGraph** 1.3.6 (MIT, 47k stars) | Checkpoints graph state per thread; `PostgresSaver` for production, SQLite for development | `Send` launches one parallel run per item, count known at runtime; reducers merge | `interrupt()` waits indefinitely; the node re-runs from its start on resume, so make side effects idempotent | Works with OpenTelemetry tools such as Phoenix (LangChain integration) | Yes | [persistence](https://docs.langchain.com/oss/python/langgraph/durable-execution), [graph API](https://docs.langchain.com/oss/python/langgraph/graph-api), [interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts), [Phoenix](https://github.com/Arize-ai/phoenix), [PyPI](https://pypi.org/project/langgraph/) |
| **Claude Agent SDK** 0.2.205 | Sessions can be resumed or forked; not a workflow engine | Subagents in parallel, up to 64 at once by default | Permission prompts per tool | Built-in OpenTelemetry traces, metrics, logs; `max_budget_usd` cap | Library is free; use is under Anthropic's commercial terms | [overview](https://code.claude.com/docs/en/agent-sdk/overview), [subagents](https://code.claude.com/docs/en/agent-sdk/subagents), [observability](https://code.claude.com/docs/en/agent-sdk/observability) |
| **OpenAI Agents SDK** 0.30.0 (MIT, 32k) | Via Temporal, Dapr, Restate or DBOS integrations | `asyncio.gather` | `needs_approval` pauses; state serialises to JSON | Tracing on by default | Yes | [HITL](https://openai.github.io/openai-agents-python/human_in_the_loop/), [running agents](https://github.com/openai/openai-agents-python/blob/main/docs/running_agents.md), [tracing](https://github.com/openai/openai-agents-python/blob/main/docs/tracing.md) |
| **CrewAI** 1.15.56 (MIT, 62k) | `@persist` snapshots to SQLite after each method | Multiple `@start` methods "often in parallel" | `@human_feedback`; free-text replies are classified by an LLM when `emit` is used | `usage_metrics` token totals, flow plots | Yes; needs Python below 3.14 | [flows](https://docs.crewai.com/en/concepts/flows), [human feedback](https://docs.crewai.com/en/learn/human-feedback-in-flows), [PyPI](https://pypi.org/project/crewai/) |
| **Temporal** 1.38.0 Python SDK (MIT server, 25k) | Strongest: event history, durable timers and waits | Yes, in workflow code † | Signals and Updates with `wait_condition` | Web UI on localhost:8233 | Yes; `brew install temporal`, then a dev server | [message passing](https://docs.temporal.io/develop/python/workflows/message-passing), [repo](https://github.com/temporalio/temporal), [AI cookbook](https://docs.temporal.io/ai-cookbook) |
| **Inngest** 0.5.21 Python SDK (6k) | Step-based; state store | Concurrency and throttling controls | `step.waitForEvent` | Dashboard included | Yes, SQLite by default; server is SSPL with delayed Apache 2.0 | [self-hosting](https://www.inngest.com/docs/self-hosting), [repo](https://github.com/inngest/inngest) |
| **Prefect** 3.9.9 (Apache 2.0, 24k) | Flow and task state † | Yes † | `pause_flow_run` / `suspend_flow_run` show a form in the UI, typed by a Pydantic model | Web UI | Yes; docs do not explicitly confirm pause on self-hosted | [interactive](https://www.prefect.io/docs/v3/advanced/interactive), [repo](https://github.com/PrefectHQ/prefect) |
| **Pydantic AI** 2.85.0 (MIT, 22k) | Delegates to Temporal, DBOS, Prefect, Restate and others | Through the chosen engine | Waits recorded by the engine | Not checked | Yes | [durable execution](https://pydantic.dev/docs/ai/integrations/durable_execution/overview/) |
| **n8n** (fair-code, 216k) | Executions saved to the database | Queue mode with Redis workers, 10 jobs each by default | Agent tool approvals through Slack, Gmail, Telegram and others | Execution history in its UI † | Free for internal, personal or non-commercial use | [queue mode](https://docs.n8n.io/hosting/scaling/queue-mode/), [approvals](https://docs.n8n.io/advanced-ai/human-in-the-loop-tools/), [licence](https://github.com/n8n-io/n8n/blob/master/LICENSE.md) |
| **asyncio + Postgres queue** | You build it: a jobs table plus `SKIP LOCKED` | `asyncio.gather` | A `pending_approval` status column | You build it | Yes | [Postgres docs](https://www.postgresql.org/docs/current/sql-select.html) |
| **DBOS** 3.9.0 (MIT, 1.8k), not on the brief but relevant | Library only; checkpoints steps to SQLite or Postgres, no server | Queues | Not confirmed on the page read | Optional paid control plane | Yes | [guide](https://docs.dbos.dev/python/programming-guide) |

### Inferences
- Recommended stack: LangGraph for the pipeline, plain Python nodes, the Anthropic SDK called directly for the few LLM steps, Postgres for state and leads, n8n for Slack approval and CRM hooks, and HubSpot as the CRM.
- Avoid free-form agent chat frameworks for the core path. CrewAI's `emit` classification is an example of a hidden LLM call; exact-match button replies avoid it.
- The Claude Agent SDK is best kept for the single identification loop, or skipped. It runs the Claude Code binary as a child process, which is more machinery than one capped loop needs.
- If a second reviewer prefers fewer dependencies, DBOS or Prefect is a credible fallback.

### Gaps
- LangSmith, Pydantic Logfire and n8n Community-edition limits were not checked.
- The fixed token overhead of a Claude Agent SDK call versus a plain API call has no official figure. Measure it with a trivial prompt before relying on it.

## Which token-saving techniques have measured savings?

### Takeaway
Deduplication, early-exit gates and a cheap-first cascade fit this pipeline. Semantic caching does not: each lead is new, and loose thresholds return wrong answers on 11% to 34% of requests. Compaction only pays on long sessions, which a typed-record design avoids.

### Cited Findings

| Technique | Measured result | Source type | Use here? |
|---|---|---|---|
| Cascade (FrugalGPT) | Up to 98% cost cut at GPT-4 quality; 2023 models — [paper](https://arxiv.org/abs/2305.05176) | Academic | Yes |
| Learned routing (RouteLLM) | Versus a random router at 50% quality-gap recovery: 3.66x on MT-Bench, 1.41x on MMLU, 1.49x on GSM8K — [paper](https://arxiv.org/html/2406.18665v4) | Academic | Pattern only; no need to train a router |
| Low effort, re-run failures at high | About 40% cheaper than all-high at the same pass rate; needs a reliable failure check — [Claude docs](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence) | Vendor | Yes |
| Pruning messages between agents (AgentPrune) | 28.1% to 72.8% fewer tokens; $5.6 vs $43.7 at comparable results — [paper](https://arxiv.org/abs/2410.02506) | Academic | Yes, as typed records |
| Replacing old tool results with one-line extracts | 39% saved on a long run, little on a short one — [Claude docs](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence) | Vendor, earlier model | Avoided by design |
| Compaction | 32% saved on a long run; context editing added 73% on a short run — [Claude docs](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence) | Vendor, earlier model | No |
| Semantic caching (vCache) | Up to 12.5x higher hit rate and 26x lower error than static thresholds — [paper](https://arxiv.org/abs/2502.03771) | Academic, ICLR 2026 | No |
| Semantic caching, loose static threshold | Wrong answer on 11% to 34% of requests (authors say noisy labels overstate this) — [paper](https://arxiv.org/abs/2611.40702) | Academic | No |

- An advisor model (cheap executor, expensive adviser) gained 1.7 points for 2.1x the cost on coding, at the edge of noise. Vendor data. — [Claude docs](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)
- LangGraph can cache node results by input, which gives exact-match caching without similarity risk. — [LangGraph](https://docs.langchain.com/oss/python/langgraph/graph-api)

### Inferences
- Cascade break-even on price: Sonnet 5.6 costs 20x Haiku 5.5 per token, so "Haiku first, escalate on low confidence" is cheaper whenever fewer than 95% of items escalate (1 - 1/20), assuming equal token counts.
- Pass typed records between stages. A `Lead` record of 300 to 800 tokens replaces a transcript that can reach tens of thousands. Store raw evidence in Postgres and pass its ID.
- Use an exact-match cache keyed on content hash, prompt version and model, so retries and re-runs cost nothing.
- Self-reported model confidence is a weak escalation signal. Prefer checkable ones: a required field is empty, two sources disagree, or the handle does not resolve.

### Gaps
- No controlled test was found of typed records versus full transcripts between agents. AgentPrune is the closest proxy.
- RouteLLM and FrugalGPT predate current models and prices, so their percentages should not be quoted as expected savings here.
- A search snippet claimed an independent vCache re-implementation had 62% to 92% wrong hits. The cited paper's abstract page did not confirm it, so it is excluded.

## How should token use be measured and capped, and how should quality be evaluated?

### Takeaway
Log every call's usage with a `lead_id` and `stage`, price it in code, and enforce caps before the call, because tracing tools alert but do not block. Protect quality with a 20 to 50 case golden set per LLM stage that runs whenever a prompt, model or effort setting changes.

### Cited Findings

**Measuring**
- OpenTelemetry's GenAI conventions have moved to their own repository and are still marked "Development", so attribute names can change. — [notice](https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-spans/); [GenAI repo](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/client-inference.md)
- Useful attributes: `gen_ai.operation.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`, `gen_ai.usage.cache_write.input_tokens`, `gen_ai.agent.name`, `gen_ai.conversation.id`. Message content is opt-in. — [GenAI span registry](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/registry/spans/gen_ai.client.inference.md)
- Accounting trap: OpenTelemetry's `input_tokens` should include cached tokens, while Langfuse requires mutually exclusive buckets and double-counts overlaps. — [GenAI span registry](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/registry/spans/gen_ai.client.inference.md); [Langfuse](https://langfuse.com/docs/observability/features/token-and-cost-tracking)
- Anthropic reports uncached input, cache writes, cache reads and output separately; each is priced at its own rate. — [Claude docs](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)
- Langfuse infers cost from usage and a model price table, supports custom prices, and can alert when spend crosses a threshold. The page describes no hard cap. — [Langfuse](https://langfuse.com/docs/observability/features/token-and-cost-tracking)

**Hosting the tracing tool**

| Option | Footprint | Licence or price |
|---|---|---|
| Langfuse self-hosted | 7 services; minimum 4 cores, 16 GiB RAM, 100 GiB disk — [Langfuse](https://langfuse.com/self-hosting/deployment/docker-compose) | Core features need no licence key — [Langfuse](https://langfuse.com/self-hosting/license-key) |
| Langfuse Cloud Hobby | None | Free: 50,000 units a month, 30 days of data, 2 users — [Langfuse](https://langfuse.com/pricing) |
| Arize Phoenix | One container or `uvx arize-phoenix serve`; OpenTelemetry-based, with datasets, evals and cost totals | Elastic License 2.0 — [Phoenix](https://github.com/Arize-ai/phoenix) |

**Capping**
- The Claude Agent SDK has `max_budget_usd`, subagent depth (default 3) and concurrency (default 64) limits. Its cost figures are client-side estimates, not billing data. — [subagents](https://code.claude.com/docs/en/agent-sdk/subagents); [cost tracking](https://code.claude.com/docs/en/agent-sdk/cost-tracking)
- Claude Console workspaces accept a monthly spend limit, which Anthropic describes as the backstop. — [Workspaces](https://platform.claude.com/docs/en/manage-claude/workspaces); [Claude docs](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)

**Evaluating**
- Start with 20 to 50 tasks drawn from real failures. Prefer deterministic graders, use model graders for open-ended output, and calibrate them against humans. — [Anthropic, Jan 2026](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)
- Keep regression evals near a 100% pass rate, and track cost and tokens per task on a fixed task bank. For customer-facing agents use pass^k: a 75% per-trial success rate gives about 42% over three trials. — [Anthropic](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)
- Compare models on cost per completed task, because failed attempts still bill. — [Claude docs](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)

### Inferences
- Self-hosted Langfuse asks for 16 GiB of this Mac's 24 GB. Phoenix is the lighter local choice; Langfuse Cloud's free tier is the better-known name but needs a sign-up by the user.
- Suggested caps, set from the worked estimate (a full lead costs about $0.04):

| Level | Cap | On breach |
|---|---|---|
| Identification loop | 6 turns | Mark "unidentified" and stop |
| Per lead | $0.10 | Park for human review |
| Per day | $1.00 | Stop LLM stages; collection continues |
| Per month | $20 workspace limit | API rejects calls |

- Circuit breaker: check a Postgres ledger before each call (`spent + estimated_max <= cap`), and also open the breaker after repeated errors or a spike in average tokens per stage.
- Evals per stage: triage (precision and recall on labelled clusters), identification (exact match on known viral people), drafting (code checks for facts and required disclosures, then a rubric judge), negotiation (assert that no message ever offers above the budget).
- Also audit a random sample of items the gates rejected. Otherwise a cheap gate can silently drop good leads.
- Eval cost is small. 50 drafts on Sonnet 5.6 is about $0.63 (2,800 in, 700 out each). Judging them with Opus 5.6 is about $1.10 (3,000 in, 500 out each). Batch halves both.

### Gaps
- No published benchmark was found for evaluating personalised creator outreach. The golden set has to be hand-labelled.

## How should MCP be used, and what does it cost in tokens?

### Takeaway
Do not put MCP inside the pipeline; call APIs directly from code, which costs no tokens. Expose the finished pipeline as a small MCP server of about 6 tools, so a manager can ask Claude "what's trending, and approve draft 3".

### Cited Findings
- One vendor test (OpenRouter, Oct 2026, one task on one server) with Sonnet 5.5 used 1,421 input tokens through a CLI, 23,228 with 2 MCP tools, 59,417 with 46 tools and 101,351 with 91 tools. — [OpenRouter](https://openrouter.ai/blog/insights/mcp-vs-cli-vs-skills)
- In the same test, 46 tool definitions added 19,436 tokens to every Haiku 5.5 request. One untrimmed tool result cost about 20,400 tokens on Sonnet, more than all 46 definitions. — [OpenRouter](https://openrouter.ai/blog/insights/mcp-vs-cli-vs-skills)
- Capping results at 4,000 characters cut the 2-tool run from 23,228 to 5,357 tokens. — [OpenRouter](https://openrouter.ai/blog/insights/mcp-vs-cli-vs-skills)
- Tool search roughly halved Sonnet's cost in that test but increased Haiku's. — [OpenRouter](https://openrouter.ai/blog/insights/mcp-vs-cli-vs-skills)
- Anthropic says a typical five-server setup uses about 55,000 tokens of definitions before any work. Vendor figure. — [Tool search](https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-search-tool)
- Anthropic's example of calling MCP tools through code cut 150,000 tokens to 2,000 (98.7%). It is an illustrative vendor example, not a benchmark. — [Anthropic, Nov 2025](https://www.anthropic.com/engineering/code-execution-with-mcp)
- Tools from Anthropic's MCP connector cannot be called programmatically. — [Programmatic tool calling](https://platform.claude.com/docs/en/agents-and-tools/tool-use/programmatic-tool-calling)
- The official MCP Python SDK (2.4.1) turns a typed Python function into a tool with a decorator and supports stdio and Streamable HTTP. — [MCP Python SDK](https://py.sdk.modelcontextprotocol.io/); [PyPI](https://pypi.org/project/mcp/)
- HubSpot runs a hosted MCP server with read and write access to CRM records over OAuth. — [HubSpot](https://developers.hubspot.com/mcp)

### Inferences
- OpenRouter's figures work out at about 420 tokens per tool on Haiku (19,436 / 46). Six tools would cost about 2,500 tokens per request, or $0.00025 on Haiku 5.5 and $0.005 on Sonnet 5.6 uncached.
- Suggested tools: `list_moments`, `get_lead`, `get_draft`, `approve_draft`, `set_budget`, `pipeline_costs`. Return short records and IDs, never raw evidence.
- Approval tools must be enforced server-side. A model's request is not a human approval, so require a confirm step the model cannot complete itself.
- HubSpot's MCP is useful for ad-hoc questions. Scheduled CRM sync should use the normal API.

### Gaps
- No rigorous independent benchmark was found comparing MCP with direct API calls on identical tasks. The available tests are vendor or personal blogs.

## Worked estimate: 1,000 raw signals a day down to about 5 drafts

### Takeaway
Under the assumptions below, the naive design uses about 97.8M tokens a day and the gated design about 215,000, a ratio of roughly 450 to 1. In dollars that is $431 a day (Opus 5.6, no caching) against $0.19 a day, or about $0.04 per drafted outreach. Haiku 5.5 is cheap enough that even the naive design costs about $11 a day on it, so model choice matters as much as gating.

### Cited Findings
- Unit prices are from [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing); a fetched page is assumed at 2,500 tokens from the same page.
- The naive agents' 10,000-token prefix assumes 2,000 tokens of instructions plus 8,000 of tool definitions, about 19 MCP tools at the ~420 tokens per tool implied by [OpenRouter](https://openrouter.ai/blog/insights/mcp-vs-cli-vs-skills).
- Task cost in a loop grows roughly with the square of the turn count, because each turn resends the conversation. — [Claude docs](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)

### Inferences

Everything in this section is modelled arithmetic, not measurement. The funnel counts, turn counts and token sizes are assumptions to replace with logged data.

**(a) Naive design: every agent is an LLM loop with tools, passing transcripts**

Formula per run: input = n x (P + U) + (R + O) x n(n-1)/2, and output = n x O. Here n is turns, P the 10,000-token prefix, U the user input, R the tool result per turn, and O the output per turn including thinking.

| Stage | Runs | n | U | R | O | Input per run | Input per day | Output per day |
|---|---|---|---|---|---|---|---|---|
| Triage | 1,000 | 3 | 500 | 2,500 | 400 | 40,200 | 40.20M | 1.200M |
| Cluster and score | 1,000 | 2 | 1,500 | 1,500 | 400 | 24,900 | 24.90M | 0.800M |
| Identify | 100 | 8 | 5,000 | 2,500 | 400 | 201,200 | 20.12M | 0.320M |
| Enrich | 40 | 8 | 8,000 | 2,500 | 400 | 225,200 | 9.01M | 0.128M |
| Draft and critic | 5 | 6 | 12,000 | 500 | 800 | 151,500 | 0.76M | 0.024M |
| Reply and negotiate | 3 | 4 | 15,000 | 2,500 | 400 | 117,400 | 0.35M | 0.005M |
| **Total** | | | | | | | **95.34M** | **2.48M** |

Example, triage: 3 x 10,500 + 2,900 x 3 = 31,500 + 8,700 = 40,200 input tokens per run.

| Naive cost per day | No caching | With 5-minute caching |
|---|---|---|
| Opus 5.6 | 95.34 x $4 + 2.48 x $20 = **$430.89** | $133.53 |
| Sonnet 5.6 | 95.34 x $2 + 2.48 x $10 = **$215.44** | $66.76 |
| Haiku 5.5 | 95.34 x $0.10 + 2.48 x $0.50 = **$10.77** | $3.75 |

- The caching column assumes the shared prefix is always warm and each new token is written once: 13.53M written at 1.25x and 81.81M read. It is a best case.
- Tool definitions alone are 49.3M of the 95.3M input tokens (6,162 turns x 8,000), so over half the naive bill is unused tool schemas.

**(b) Gated design: code first, single structured calls, typed records**

Assumed funnel: 1,000 signals → 600 after dedupe → 120 clusters → 40 past the velocity score → 15 past triage → 10 identified → 5 approved for drafting → 7 draft calls (40% redrafted).

| Step | Model | Calls | In / out per call | Input | Output | Cost |
|---|---|---|---|---|---|---|
| Collect, dedupe, cluster, score | Code and local embeddings | 1,000 | 0 | 0 | 0 | $0 |
| Triage | Haiku 5.5 | 40 | 1,500 / 150 | 60,000 | 6,000 | $0.0090 |
| Identify: extract | Haiku 5.5 | 15 | 4,000 / 300 | 60,000 | 4,500 | $0.0083 |
| Identify: escalate 20% | Sonnet 5.6 | 3 | 6,000 / 800 | 18,000 | 2,400 | $0.0600 |
| Enrich: reconcile | Haiku 5.5 | 10 | 1,500 / 150 | 15,000 | 1,500 | $0.0023 |
| Draft | Sonnet 5.6 | 7 | 2,800 / 700 | 19,600 | 4,900 | $0.0882 |
| Judge draft | Haiku 5.5 | 7 | 1,500 / 150 | 10,500 | 1,050 | $0.0016 |
| Classify reply | Haiku 5.5 | 3 | 1,200 / 100 | 3,600 | 300 | $0.0005 |
| Word counter-offer | Sonnet 5.6 | 2 | 3,000 / 600 | 6,000 | 1,200 | $0.0240 |
| **Total** | | **87** | | **192,700** | **21,850** | **$0.194** |

Check: Haiku 149,100 in and 13,350 out = $0.0216. Sonnet 43,600 in and 8,500 out = $0.1722. The sum is $0.1938.

| Result | Naive (Opus, no cache) | Naive (Haiku, no cache) | Gated |
|---|---|---|---|
| Tokens per day | 97.8M | 97.8M | 0.215M |
| LLM cost per day | $430.89 | $10.77 | $0.19 |
| LLM cost per draft (5 a day) | $86.18 | $2.15 | $0.039 |
| LLM cost per 30 days | $12,927 | $323 | $5.81 |

**Sensitivity**

| Change | Gated cost per day |
|---|---|
| Base case | $0.19 |
| Opus 5.6 instead of Sonnet 5.6 | $0.37 |
| Sonnet 5.6 everywhere | $0.60 |
| Triage all 600 deduped signals on Haiku | $0.32 |
| Triage all 1,000 signals on Haiku (no gate at all) | $0.41 |
| Output tokens 3x higher (heavy thinking) | $0.38 |
| Every token count 3x higher | $0.58 |

- Naive Opus with 3x output tokens would be $529.96 a day.

**What this means for the design**
- Gating before Haiku saves tokens, but only about $0.22 a day. Loosen that gate and accept more false positives if recall matters. Gate hard before Sonnet, before any loop, and before paid lookups.
- 89% of the gated LLM cost is 12 Sonnet calls. That is where prompt length and redraft rate are worth tuning.
- Caching saves about $0.003 a day on the gated triage calls. Turn it on for loops and do not build around it.
- LLM spend stops being the main cost. If Claude's web search is used at $10 per 1,000 searches, 30 searches a day (2 per candidate for 15 candidates) is $0.30, more than all the tokens. The naive design at 1 to 3 searches per run would make about 1,420, or $14.20. Contact-data and social-data APIs are likely larger still.
- Modelled tokens per drafted outreach fall by more than 99% against an all-LLM baseline. Run the naive version on a small sample (for example 20 signals) to replace "modelled" with "measured".

### Gaps
- Funnel ratios have no published source. The 18.9% near-copy rate is for news only, and the 40% dedupe and 12% cluster rates here are guesses.
- Thinking tokens on Sonnet 5.6 and Opus 5.6 cannot be disabled and were not measured. The 3x output row is the hedge.
- Enrichment, social-data, email-sending and creator-payment costs are outside this estimate.
