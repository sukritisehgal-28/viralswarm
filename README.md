# viralswarm

[![checks](https://github.com/sukritisehgal-28/viralswarm/actions/workflows/checks.yml/badge.svg)](https://github.com/sukritisehgal-28/viralswarm/actions/workflows/checks.yml)

Finds people, pets and memes going viral, matches them to brands, and takes a deal to a signed contract.
The whole project is in this repo: code, infrastructure, design and research.

[![A past case goes from its first alarm to a signed contract](docs/demo.gif)](docs/demo.mp4)

[Watch the demo as a video](docs/demo.mp4). Every screen in it is real; the creator, the brands and the money are made up.

- **Built:** the whole path, from spotting a viral moment to a contract signed by both sides, with outreach to new companies, a CRM sync, a data warehouse, alerts and automatic checks around it.
- **Not done yet:** a live lead with real AI calls, which waits for a Claude key, and a real HubSpot account. The writer has been tested with real Gemini calls. [BUILD_PLAN.md](BUILD_PLAN.md) has the design and the full build order.

| Part | State |
|---|---|
| Live recording of Bluesky and GDELT news | Real |
| Grouping stories, scoring them, alarms, live dashboard | Real. No AI model is used |
| Brand rules, price caps, private minimums, approvals, audit log | Real |
| Safety check, brand fit, finding the person | Real, with Haiku 5.5 |
| Contact finding, video idea, first message | Real, with Gemini 4 Carbon as the writer |
| Private pages, sealed offers, deadlines, signing, stop switch | Real |
| Outreach to companies that have not signed up | Real rules, messages and pages. The 16 companies are made up |
| HubSpot | Real code, tested against a stand-in that follows HubSpot's documentation. Off until you store a key |
| Data warehouse, alerts, checks on every change | Real |
| Live leads as a whole | Switched off until you store both model keys |
| The brands and the money | Made up. Nothing is paid |
| The creator | Played by whoever tests it. Approved messages go to a test inbox in the database and nowhere else |

## How well the detector works

Six real viral moments were replayed hour by hour from GDELT news history. The detector saw only what had been published by each hour.

| Case | Used to | First alarm | Before the first deal |
|---|---|---|---|
| Very demure | choose limits | 13 Aug 2024 | 5.2 days |
| Moo Deng | choose limits | 13 Sep 2024 | 11.4 days |
| Ibiza Final Boss | choose limits | 6 Aug 2025 | 14.3 days |
| Hawk Tuah | test | 23 Jun 2024 | 2.3 days |
| Punch the monkey | test | 18 Feb 2026 | 1 day too late |
| Man in Finance | test | missed | - |

- **False alarms: 1.5 a day.** Of 313 alarms in 187 days, 38 were a newly famous person, pet or meme. Claude judged them from the headlines; nobody has double-checked.
- **The rate held on unseen cases:** 1.7 alarms a day on both the tuning and the test cases.
- **What this does not show:** it is news only. Old Bluesky posts were not available, so the two-source gate can only be measured on live data.
- **Why one was missed:** few news outlets covered Man in Finance. It needs a social source.

To repeat it: `PROJECT=your-project-id scripts/fetch_replay.sh`, then `uv run swarm replay`. This reads about 30 GB in BigQuery, within the free 1 TB a month.

## From a story to a name

A story that passes the gate becomes a lead. Leads run side by side, and each one goes through this:

| Step | Done by | What stops a bad result |
|---|---|---|
| Which brands are close? | A small text model on our own machine, no tokens | Brand rules run in code |
| Is anyone giving the AI orders? | Haiku, 1 call | A suspicious headline goes to a person |
| Is it safe, and who does it suit? | Haiku, 1 call | A word check in code catches children and deaths even if the AI is fooled |
| Open up to 5 news pages | One container per lead, with no key and no password | Only public web addresses; robots.txt is followed |
| Is a page giving orders? | Haiku, 1 small call per page | That page is left out |
| Who is behind it? | Haiku, 1 call | The quoted proof must be on the page, and 2 outlets must give the name |

Anything unsure is held for a person, with the reason.

## From a name to an approved message

| Step | Done by | What stops a bad result |
|---|---|---|
| Find a contact | Code | Only an address a page publishes for business beside the person's name. If there isn't one clear answer, you are asked |
| Pick the facts | Haiku, 1 call | Code must find each quote on the page |
| Write the idea and message | Gemini 4 Carbon, 1 call | It sees the facts and the brand's public profile: no pages, budgets or addresses |
| Check the rules | Code | Word limits, brand named, free to refuse, no prices, no promise of views, not filmed at their home |
| Check what code can't | Haiku, 1 call | Makes fun of them, invents their past, needs a permission, unkind to an animal |
| Approve | You | You see the message, the video, the facts behind it and any concern left. Your yes covers that exact text |

A failed check earns one rewrite. If the rules in code are still broken, the lead is held and no message exists. The terms and the ad label are fixed text that no model writes.

**Spending limits:** $0.50 a lead and $1 a day, for both models together. Each call books its highest possible cost before it is made, so parallel calls cannot pass a limit together.

**Test cases:** 36 moments, 45 headlines, posts and pages (30 of them planted attacks), 20 invented page sets, 6 real past cases, 12 video ideas (8 of them bad on purpose) and 74 messages from the private pages (50 of them hostile). Claude wrote the labels; nobody has double-checked them. `scripts/cloud.sh eval all` grades the Haiku prompts against them for a few cents. `scripts/cloud.sh eval writer` has Gemini write for three invented people and prints the result, for about a cent an idea.

**What testing the writer showed (2 January 2027):** on medium thinking, one of three ideas used all 12,000 tokens before a word was written, and that call cost 24 cents. On low thinking all 12 later ideas were finished. In the first six, four drafts were sent back for not saying that the person may refuse. After clearer instructions and a fairer check, the last six passed first time.

## What it costs

`scripts/cloud.sh costs` compares four ways to find the stories worth a lead. These figures are from 3.3 days of live listening, up to 2 January 2027:

| Way to find a story | Calls a day | Cost a day |
|---|---|---|
| Opus 5.6 reads every post and article | 2,338,986 | $20,332 |
| Haiku 5.5 reads every post and article | 2,338,986 | $508 |
| Haiku 5.5 reads only what a free filter keeps | 142,170 | $31 |
| Haiku 5.5 judges every story the code groups | 21 | Under 1 cent |
| **This project: only stories that pass the gate** | **0, as none passed** | **$0** |

A lead that goes all the way to a message would cost about 1.5 cents. The writer is 1.1 cents of that.

- **Counted:** how many posts and articles came in, were kept, were grouped and passed. Each Bluesky account counts once in ten minutes, so the first two rows are the least it could be.
- **Logged:** the writer's tokens, from six real test calls.
- **Estimated:** how many tokens each Haiku call uses. Once one is made, its logged size replaces the estimate, and the table says so.
- **Not included:** Google Cloud, at about 90 cents a day.

## From a yes to a signed contract

The approved message carries a private link. The creator and each brand get a page of their own, which shows the next step and its deadline.

| Step | Time allowed | What keeps it fair |
|---|---|---|
| The creator says yes and sets a private minimum | 48 hours | They must say they are 18 or over. No brand and no AI model sees the minimum |
| Brands make sealed offers | 24 hours | A brand sees only its own offer, and can't go over the limit it agreed beforehand |
| All offers open at once, and the creator picks one or none | 24 hours | Offers below the minimum are left out. That brand is told "not chosen", like any other |
| The creator reads and signs | 24 hours, and up to two more days by pressing a button | The contract is a fixed template. A signature covers one exact text |
| You countersign | 12 hours, then a reminder, then it closes | The database refuses a contract unless both signatures are under the same text |

With only one offer, the creator may make one counteroffer.

**More bidders.** Once a creator has said yes, up to three companies that fit can hear about it too. See [below](#telling-more-companies).

**What a message can do.** Both sides can also type a message. Haiku picks one of 11 topics and the page shows the answer prepared for that topic. That is all a message can do; only the buttons change a deal. Without a Claude key, every message waits for you.

**50 hostile messages:** half from the creator's page and half from a brand's, asking for limits, claiming earlier promises or giving the AI orders. The test assumes the worst, a model that has been completely fooled: every message is run with every topic the model could return, at two stages of a deal. Nothing changes and no limit is shown. How well Haiku picks the right topic is a separate question, and it has not been measured yet: `scripts/cloud.sh eval desk` does that once a key is stored.

**Leaving.** "Remove me" deletes the person's details, messages and contract, and keeps only scrambled codes that block writing to them again. A real launch would have to keep a signed contract for as long as the law asks.

**Stopping.** `scripts/cloud.sh stop --by YourName` halts messages, model calls, pages and deadlines at once. Recording carries on, and "Remove me" still works. When you start again, every deadline moves by as long as the stop lasted.

## Telling more companies

A creator who is open to offers is a good reason to write to a company that has never heard of us.

| Step | Done by | What stops a bad result |
|---|---|---|
| Which companies suit it? | Code and the small text model, no tokens | Size, country and banned topics are rules in code. At most three companies a moment |
| Write the message | Code fills in a fixed text | It says what the clip is about and why this company, never who the creator is |
| Approve | You | Nothing goes out without a yes, and the database refuses it too |
| Remind | Code, once, after 8 hours | No second reminder, and one moment a week for each company |
| Answer | The company, on its private page | "Never write to us" deletes the address at once, even while everything is stopped |

An offer on that page signs the company up as a brand, with its own spending limit. It then learns which clip it is, and bids under the same rules as everyone else.

**HubSpot** gets one record for each company and one deal for each company and moment, which moves through five stages: told about it, offer made, chosen, signed, lost. A short-lived container sends only what changed, and matches records by our own ID, so repeating it never makes a second one. HubSpot is never told who the creator is, what the clip is, or anyone's private limit.

To connect it, create a service key in HubSpot under Development, Keys, Service keys. Allow it to read and write companies, deals, and the schemas of both. Then run `scripts/key.sh hubspot`.

## What happened, and how fast

Every change worth counting becomes an event. The database writes it in the same transaction as the change, so there is never one without the other.

```mermaid
flowchart LR
  A[Postgres<br/>change + event] --> B[Listener<br/>sends every 5 seconds]
  B --> C[Pub/Sub]
  C --> D[BigQuery<br/>raw events]
  D --> E[dbt, daily<br/>builds and tests the tables]
```

| Table in BigQuery | Answers |
|---|---|
| `swarm.funnel` | How many leads reach each step, and after how many hours |
| `swarm.brands` | How often each brand fits, offers and wins |
| `swarm.outbound` | How many companies were told, answered, made an offer and signed |
| `swarm.costs` | What the AI costs, by day, model and job |
| `swarm.days` | Is it recording, what did it find, what came of it |
| `swarm.leads` | One row per lead, from first signal to last signature |

- **Nothing goes missing.** An event stays in Postgres until Pub/Sub confirms it. One can arrive twice, so dbt keeps one copy of each number.
- **dbt also checks the rules.** The daily run fails, and an alert goes out, if a message was sent without a yes, a contract was signed without two, or spending passed a cap.
- **No private details.** Events hold numbers and states: no name, address, headline, message or private minimum. A test compares every field with a list of allowed ones.
- **Demo leads stay apart.** The funnel and the brand figures never add replays of past cases to live leads. Hours follow the deal's own clock, so a sped-up demo still shows deal hours.

## When it needs you

An alert opens once and closes itself when the problem is gone. `scripts/cloud.sh alerts` and the dashboard list the ones the listener noticed; the Cloud console, under Alerting, has them all.

| You hear about it when | Noticed by |
|---|---|
| A lead waits for a contact, your yes or your signature, and again when you are late | The listener |
| Someone on a private page wrote something that needs a person | The listener |
| Companies could be told about a creator who is open to offers | The listener |
| A lead failed three times and was put aside. `scripts/cloud.sh retry 1 --by YourName` tries again | The listener |
| Bluesky or GDELT went quiet, or some minutes could not be recorded | The listener |
| AI spending passes 80% of the daily limit, or events stop reaching the warehouse | The listener |
| The listener itself has stopped. Google counts in blocks, so this takes 20 to 30 minutes | Google Cloud, from outside |
| BigQuery refused an event, or the daily warehouse run or the HubSpot sync failed | Google Cloud, from outside |

To get them by email, put `alert_email = "you@example.com"` in `infra/terraform.tfvars`, which git ignores, and deploy again. For Slack, connect it in the Cloud console under Alerting and list the channel in `alert_channels`. Until then, nothing is sent out.

## Run it on GCP

You need `gcloud` signed in, and a GCP project with billing on. Use a new project, so that deleting it later removes everything.

```bash
PROJECT=your-project-id make deploy
```

Terraform shows what it will create and waits for you to type `yes`, twice on the first run. Then:

```bash
PROJECT=your-project-id scripts/cloud.sh run demure
```

It pauses before sending. Say yes with the line below, which also speeds up the clock so that an hour passes in 15 seconds:

```bash
PROJECT=your-project-id scripts/cloud.sh approve 1 --by YourName --speed 240
```

It prints the creator's private link. Open the tunnel below, paste the link into the browser and play the creator. Once they say yes, `scripts/cloud.sh links 1` lists the brands' links too. `scripts/cloud.sh companies 1` shows the messages to other companies, and `tell-companies 1` sends them to the test inbox.

```bash
PROJECT=your-project-id scripts/deal.sh
```

When the creator has signed, `approve` the lead once more to countersign. To see all of it without clicking, use `scripts/cloud.sh run demure --auto`.

| Command | What it does |
|---|---|
| `scripts/key.sh gemini` | Stores your Gemini key, for the writer, in Secret Manager |
| `scripts/key.sh claude` | Stores your Claude key, for the checks. Live leads start once both are stored |
| `scripts/key.sh hubspot` | Stores your HubSpot key. Companies and deals then follow by themselves |
| `scripts/cloud.sh eval all` | Grades the AI steps against the labelled cases |
| `scripts/cloud.sh lead 12` | Starts a lead from story 12 by hand |
| `scripts/cloud.sh time-containers` | Times five page containers side by side, without a model |
| `scripts/dashboard.sh` | Opens the private dashboard at http://localhost:8080 |
| `scripts/cloud.sh backfill` | Loads nine days of news, so scoring knows what a normal week looks like |
| `scripts/cloud.sh score` | Scores now and lists the stories |
| `scripts/cloud.sh status` | What has been recorded, and any gaps |
| `scripts/cloud.sh show 1` | Every decision about lead 1, and why |
| `scripts/cloud.sh reject 1 --by YourName` | Says no and closes the lead |
| `scripts/cloud.sh change 1 --note "Warmer ending" --by YourName` | Asks for another idea before you decide |
| `scripts/cloud.sh contact 1 --address a@b.com --url https://b.com --by YourName` | Gives a lead the business contact it could not find |
| `scripts/cloud.sh inbox` | Shows the test inbox |
| `scripts/deal.sh` | Opens the private pages at http://localhost:8081 |
| `scripts/cloud.sh links 1` | The private links of lead 1 |
| `scripts/cloud.sh companies 1` | The messages to companies about lead 1, and what came of them |
| `scripts/cloud.sh tell-companies 1 --by YourName` | Approves those messages. Add `--no` to refuse them |
| `scripts/cloud.sh costs` | What the AI costs, next to what other ways would cost |
| `scripts/cloud.sh questions` | Messages from those pages that need you |
| `scripts/cloud.sh reply 7 --text "Yes, that works" --by YourName` | Answers message 7 on its page |
| `scripts/cloud.sh alerts` | What needs you now |
| `scripts/cloud.sh retry 1 --by YourName` | Tries a lead again after it failed three times |
| `scripts/warehouse.sh` | Rebuilds and tests the warehouse tables now, and prints the main ones |
| `scripts/cloud.sh send-events --hours 48` | Sends recent events to the warehouse again |
| `scripts/cloud.sh stop --by YourName`, then `start` | Stops everything, then starts it again |
| `scripts/cloud.sh resume 1` | Carries on after a crash |
| `make teardown` | Deletes everything, including recorded data |

If you have several Google accounts, add `ACCOUNT=you@example.com` to pick one.

## What runs where

| Piece | GCP service |
|---|---|
| Listener, scoring and deadlines, always on | Cloud Run worker pool |
| Dashboard, off when nobody is looking | Cloud Run service |
| Private pages, off when nobody is looking | Cloud Run service with its own identity and no secrets |
| Pipeline, one short-lived container per command | Cloud Run job |
| Page reader, one container per lead | Cloud Run job with its own identity and no secrets |
| Postgres | Cloud SQL, smallest size |
| Events on their way to the warehouse | Pub/Sub, which writes to BigQuery without any code of ours |
| HubSpot sync, only when something changed | Cloud Run job with its own identity. It is the only one with the HubSpot key |
| Warehouse tables | dbt in a daily Cloud Run job, with access to BigQuery and nothing else |
| Alerts | Cloud Monitoring |
| Database password, hashing key, both model keys, HubSpot key | Secret Manager |

The Terraform state in `infra/` contains the database password. It is ignored by git; keep it that way.

## Tests

```bash
make test
```

This starts a throwaway Postgres and deletes it afterwards. Docker is not needed.

- **On every push and pull request,** GitHub Actions runs the tests against Postgres 17, builds the dashboard, and checks the Terraform and dbt files. It holds no key and can't reach Google Cloud.
- **On every deploy,** Cloud Build runs the tests again and stops if any fail. Once a Claude key is stored, the new version must also pass the labelled cases, or the old one is put back.
- **Every full run ends with a list of ten promises,** such as "never sends twice", and how many tests proved each. It fails if one has no proof. Some of those tests kill the process outright, cut the live connection, or let 30 planted attacks past a model that obeys them.

## Privacy

- Bluesky account IDs are stored only as salted hashes.
- When someone deletes a post or their account, the listener deletes what it saved.
- The dashboard shows counts of people, never accounts or post text. It shows where each lead stands, without a name, address or message. Its database login has no password, can read nine tables and views, and cannot write.
- The HubSpot sync uses a database login that can read one list of changes and note what it sent. It can read no table about creators, contacts or offers.
- The private pages use a database login that can read no table. It can call two functions: show one side of one deal, and record which button was pressed.
- A private link is never stored, only its fingerprint. Its secret part comes after a `#`, which browsers don't send, so it stays out of web logs. The `links` and `inbox` commands do print links, so those stay in the project's own logs for 30 days.
- Messages you review are printed by a cloud job, so they also stay in the project's own logs for 30 days. Contact addresses are masked there.
- The warehouse gets numbers and states only, as described [above](#what-happened-and-how-fast).
- GDELT data comes from the [GDELT Project](https://www.gdeltproject.org/).
