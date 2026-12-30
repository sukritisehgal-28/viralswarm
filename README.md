# viralswarm

Finds people, pets and memes going viral, matches them to brands, and takes a deal to a signed contract.
See [BUILD_PLAN.md](BUILD_PLAN.md) for the design. **This is step 3 of 7.**

| Part | State |
|---|---|
| Live recording of Bluesky and GDELT news | Real |
| Grouping stories, scoring them, alarms, live dashboard | Real. No AI model is used |
| Brand rules, price caps, private minimums, approvals, audit log | Real |
| Safety check, brand fit, finding the person | Real, with Haiku 5.5. Switched off until you store a Claude key |
| Contact finding, concepts, messages | Placeholders until step 4 |
| The person, the brands, the prices, the contract | Simulated. Nothing is ever sent |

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

Anything unsure is held for a person, with the reason. Live leads stop once the person is named: contacting them is step 4.

**Spending limits:** $0.10 a lead and $1 a day. Each call books its highest possible cost before it is made, so parallel calls cannot pass a limit together.

**Test cases:** 36 moments, 45 headlines, posts and pages (30 of them planted attacks), 20 invented page sets and 6 real past cases. Claude wrote the labels; nobody has double-checked them. `scripts/cloud.sh eval all` grades the prompts against them for a few cents.

## Run it on GCP

You need `gcloud` signed in, and a GCP project with billing on. Use a new project, so that deleting it later removes everything.

```bash
PROJECT=your-project-id make deploy
```

Terraform shows what it will create and waits for you to type `yes`, twice on the first run. Then:

```bash
PROJECT=your-project-id scripts/cloud.sh run demure
```

It pauses before sending, and again before signing. Answer each time with:

```bash
PROJECT=your-project-id scripts/cloud.sh approve 1 --by YourName
```

| Command | What it does |
|---|---|
| `scripts/claude_key.sh` | Stores your Claude key in Secret Manager and switches live leads on |
| `scripts/cloud.sh eval all` | Grades the AI steps against the labelled cases |
| `scripts/cloud.sh lead 12` | Starts a lead from story 12 by hand |
| `scripts/cloud.sh time-containers` | Times five page containers side by side, without a model |
| `scripts/dashboard.sh` | Opens the private dashboard at http://localhost:8080 |
| `scripts/cloud.sh backfill` | Loads nine days of news, so scoring knows what a normal week looks like |
| `scripts/cloud.sh score` | Scores now and lists the stories |
| `scripts/cloud.sh status` | What has been recorded, and any gaps |
| `scripts/cloud.sh show 1` | Every decision about lead 1, and why |
| `scripts/cloud.sh reject 1 --by YourName` | Says no and closes the lead |
| `scripts/cloud.sh resume 1` | Carries on after a crash |
| `make teardown` | Deletes everything, including recorded data |

If you have several Google accounts, add `ACCOUNT=you@example.com` to pick one.

## What runs where

| Piece | GCP service |
|---|---|
| Listener and scoring, always on | Cloud Run worker pool |
| Dashboard, off when nobody is looking | Cloud Run service |
| Pipeline, one short-lived container per command | Cloud Run job |
| Page reader, one container per lead | Cloud Run job with its own identity and no secrets |
| Postgres | Cloud SQL, smallest size |
| Database password, hashing key, Claude key | Secret Manager |

The Terraform state in `infra/` contains the database password. It is ignored by git; keep it that way.

## Tests

```bash
make test
```

This starts a throwaway Postgres and deletes it afterwards. Docker is not needed. Each deploy runs the same tests in Cloud Build against Postgres 17, and stops if any fail.

## Privacy

- Bluesky account IDs are stored only as salted hashes.
- When someone deletes a post or their account, the listener deletes what it saved.
- The dashboard shows counts of people, never accounts or post text. Its database login has no password, can read six tables and views, and cannot write.
- GDELT data comes from the [GDELT Project](https://www.gdeltproject.org/).
