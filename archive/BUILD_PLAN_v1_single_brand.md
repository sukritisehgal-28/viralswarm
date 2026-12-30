# Build plan: viral-to-collab swarm

**What it does:** spots a person, pet or meme going viral, works out who to talk to, invites them to bid on a collab with a fictional brand ("Company A"), and tracks the deal to a signed brief.

**The rule that keeps tokens low:** many workers run in parallel, but most are plain code. A model only sees what survives scoring.

Evidence and sources for every choice here are in `reports/Viral creator GTM swarm design.md`. Cost figures are modelled, and the funnel ratios, scoring weights and price formula are guesses until step 6 replaces them with logged numbers.

## How it flows

```mermaid
flowchart LR
  subgraph L["1 Listen, in parallel, no LLM"]
    B[Bluesky]
    G[GDELT news]
    M[Mastodon]
    T[Google Trends]
    W[Wikipedia]
  end
  L --> C["2 Cluster<br/>no LLM"] --> S["3 Score and gate<br/>SQL, no LLM"]
  S -->|about 40 a day| Q["4 Screen<br/>Haiku"]
  Q -->|about 15| I["5 Identify<br/>code, Haiku, Sonnet"]
  I -->|about 10| E["6 Enrich contact<br/>code, Haiku"]
  E -->|about 5| D["7 Draft<br/>Sonnet, Haiku judge"]
  D --> H{{"You approve"}}
  H --> O["Send service<br/>test inbox only"]
  O --> N["8 Bids<br/>code decides price"]
  N --> H2{{"You approve"}}
  H2 --> X["9 Close and measure<br/>HubSpot, dbt"]
```

## The swarm

| Worker | Runs in parallel over | Uses a model? | Hard limit |
|---|---|---|---|
| Listeners | One per source | No | Obeys each source's terms; TikTok and Instagram scraping off |
| Clusterer | Batches of posts | No, local embeddings | Runs on the Mac |
| Scorer | Every cluster | No, SQL | Needs 2 sources spiking and 25 distinct authors |
| Screener | Each cluster past the gate | Haiku 5.5, one call | Drops minors, tragedy, crime, health, humiliation |
| Identifier | Each screened cluster | Code first, then Haiku, then Sonnet 5.6 | The only agent loop; 6 turns at most |
| Enricher | Each identified lead | Haiku, only to settle conflicts | Public business contacts only; one paid lookup |
| Writer and judge | Each contactable lead | Sonnet writes, Haiku checks | Cannot send |
| Deal desk | Each reply | Haiku reads, code decides, Sonnet words it | Never sees the internal price cap |
| Sender | Each approved message | No | Needs an approval record; test inbox only |

## Token rules

1. Code first, model second. Every model call must say which rule could not settle the case.
2. Workers pass a typed `Lead` record (300 to 800 tokens), never a transcript. Raw evidence stays in Postgres and is fetched by ID.
3. Haiku by default. Escalate to Sonnet only on a checkable failure, such as an empty field or two sources that disagree.
4. Fixed instructions go first in each prompt so they can be cached.
5. Every call is logged with lead, stage, tokens and dollars. Caps are checked before the call: $0.10 a lead, $1 a day, $20 a month.

Modelled result: about 215,000 tokens and $0.19 a day for 1,000 signals, plus about $0.30 of web search.

## Stack

| Piece | Job |
|---|---|
| Python, asyncio, Pydantic | Workers and typed records |
| Postgres with pgvector | Leads, evidence, queue, cost ledger |
| LangGraph | Fan-out, checkpoints, approval pauses |
| Claude API | Five stages out of nine |
| n8n | Slack approvals and CRM webhooks |
| HubSpot test account | Deal stages and lead scores |
| dbt | Funnel and cost-per-lead tables |
| Phoenix | Traces and evals |
| MCP server (optional) | Query the pipeline from Claude in a demo; cut first if short on time |
| Clay (optional) | One enrichment step |

This leaves tools out on purpose: one good choice per job beats touching everything.

## Data model

| Table | Holds |
|---|---|
| `signals` | Raw posts and articles: source, URL, author hash, time |
| `clusters` | One story each: score, parts of the score, gate result |
| `leads` | **Uploader, subject and rights holder as separate fields**, each with confidence and evidence |
| `contacts` | Address, where it was published, country, whether contact is allowed |
| `messages` | Drafts, checks, approval, send status |
| `bids` | Quote, usage terms, decision and the rule that made it |
| `llm_calls` | Lead, stage, model, tokens, dollars |

## Build order

| Step | Build | Done when |
|---|---|---|
| 1 | Postgres, typed records, one past case (Jools Lebron) through all nine stages with stubs; start recording Bluesky and GDELT | One lead reaches the end, and live signals are being saved |
| 2 | Clustering and scoring; replay six past cases through GDELT history | About 200 labelled pairs tuned; false alarms per day known |
| 3 | Screening, safety rules, identification | 20 to 50 labelled cases per stage pass on every prompt change |
| 4 | Contact lookup, drafts, Slack approval, test inbox | Nothing can send without an approval record |
| 5 | Simulated creators with hidden minimum prices; bidding | About 50 hostile replies cause zero budget breaches |
| 6 | HubSpot, dbt, dashboard, baseline comparison, MCP server | Modelled costs are replaced by logged ones |

Recording starts in step 1 because social history can't be collected later. Steps 1 and 2 need no API key and cost nothing.

## What you'll need to set up

I can't create accounts or enter keys for you. Keys go in a local `.env` file that is never committed.

| Needed at | Account | Cost |
|---|---|---|
| Step 3 | Claude API key | $5 minimum credit |
| Step 4 | Slack workspace, Mailtrap Sandbox | Free; Mailtrap allows 50 test emails a month |
| Step 4 | Hunter, optional | Free for 50 credits a month |
| Step 6 | HubSpot developer test account with a Service Key | Free; expires after 90 days without API calls |

## Risks to test early

| Risk | How we'll know |
|---|---|
| Open sources don't see viral moments before the news does | Step 2 replay for news; recorded live data for social |
| The system names the wrong person | Accuracy on labelled cases in step 3 |
| It looks over-engineered | Each worker has a one-line reason, and code-only stages are labelled |
| Someone reads the demo as a real campaign | Every bid and brand is marked simulated |

## The demo

1. A two-minute video: a story spikes, the workers fan out, a lead lands in Slack, a simulated creator tries to talk the price past the cap, and code refuses.
2. A dashboard with cost per qualified lead, and which stages used no model.
3. One failure you found and how you fixed it.
