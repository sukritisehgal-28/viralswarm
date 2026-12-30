# Build a swarm that mostly runs code

Build this as a code-driven pipeline of parallel workers that calls a model at five of its nine stages, and only after plain code has discarded most of the input. Free public feeds supply a score computed in SQL. Haiku 5.5 screens what survives and helps find the person, Sonnet 5.6 writes the messages, code decides every price, and a human approves every send. On **modelled, not measured** figures, that design uses about **215,000 tokens and $0.19 a day** for 1,000 signals, against 97.8 million tokens if every agent were an LLM loop. Three limits shape the design. Reels that never leave TikTok or Instagram are invisible to it, Reddit is closing its public API, and the account that posted a clip is often not the person to pay. Because bids come from simulated creators, claim system results (accuracy, cost, limit breaches) and never campaign results.

Choices marked *judgement* are design calls made during this research, not sourced findings.

## The idea is less crowded than it looks

Creator outreach agents are a funded category: Nectar's agent searches more than 300 million profiles and messages creators ([TechCrunch](https://techcrunch.com/2026/11/12/nectar-launches-an-ai-agent-to-automate-creator-discovery-and-outreach-for-brands/)). No product found in this research runs from a viral moment, to the ordinary person behind it, to competing bids, though that search was not exhaustive. What sets this apart is the non-creator target, the decaying time window, and published accuracy and cost per lead (*judgement*).

## Five of nine stages call a model, and that is the point

The research on multi-agent systems argues against a swarm of chatting LLMs. In a study of 260 configurations, multi-agent designs used **58% to 515% more tokens** than a single agent. A central orchestrator improved decomposable financial analysis by 80.8%, but every multi-agent design did worse on sequential planning, by 39% to 70% ([Kim et al.](https://arxiv.org/html/2512.08296v3)). Another team found failure rates of 41% to 86.7% across open-source multi-agent systems, and its most effective fix was an added verification step ([Cemri et al.](https://arxiv.org/html/2503.13657v3)). None of this work studied GTM pipelines, so it guides the design without proving it.

Your pipeline is a known sequence with wide, independent work inside each step. That calls for parallel workers directed by code. Anthropic recommends agents only where the number of steps cannot be predicted ([Anthropic](https://www.anthropic.com/engineering/building-effective-agents)), and here only one stage fits: identifying the person.

| Stage | GTM name | What runs | Model calls a day (modelled) |
|---|---|---|---|
| 1. Listen | Signal capture | One async fetcher per source | 0 |
| 2. Cluster | Deduplication | URL match, text hashing, local embeddings, image hashing | 0 |
| 3. Score | Lead scoring | SQL in Postgres | 0 |
| 4. Screen | Qualification | Keyword safety rules, then one structured call per cluster | 40 Haiku |
| 5. Identify | Entity resolution | Code lookups, then extraction, then escalation | 15 Haiku, 3 Sonnet |
| 6. Enrich | Contact waterfall | Provider APIs in a fixed order; a model only settles conflicts | 10 Haiku |
| 7. Draft and approve | Sequencing | Writer, code checks, judge, Slack approval | 7 Sonnet, 7 Haiku |
| 8. Quote and negotiate | Deal desk | A model parses, code decides, a model words the reply | 3 Haiku, 2 Sonnet |
| 9. Close and measure | CRM and attribution | Contract template, HubSpot sync, dbt models, tracked links | 0 |

**LangGraph with a Postgres checkpointer is the recommended core** (*judgement*). Its `Send` feature launches one parallel run per item ([graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)), which gives you a real, visible fan-out. Its `interrupt()` pauses indefinitely for a human, but the node reruns from the start on resume, so sending must be a separate step that is safe to repeat ([interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)). n8n handles Slack approvals and CRM hooks.

Between stages, pass a typed `Lead` record of 300 to 800 tokens and keep raw evidence in Postgres by ID. The closest published test, which pruned messages between agents, cut tokens by 28% to 73% ([AgentPrune](https://arxiv.org/abs/2410.02506)).

### The savings hold up, but the headline ratio flatters you

Every figure below is modelled arithmetic. The assumed funnel is 1,000 signals, 600 after deduplication, 120 clusters, 40 past the score, 15 past screening, 10 identified and 5 drafted. **Those ratios are guesses with no published source.** Prices are Anthropic's list rates per million tokens: $0.10 in and $0.50 out for Haiku 5.5, $2 and $10 for Sonnet 5.6, $4 and $20 for Opus 5.6 ([Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)).

| Design (modelled) | Tokens a day | LLM cost a day |
|---|---|---|
| Every agent an LLM loop, Opus 5.6, no caching | 97.8M | $430.89 |
| Same loops on Haiku 5.5, no caching | 97.8M | $10.77 |
| Same loops on Haiku 5.5, best-case caching | 97.8M | $3.75 |
| **Recommended pipeline** | **0.215M** | **$0.19** |
| Recommended pipeline, every token count tripled | 0.64M | $0.58 |

The Opus row is a straw man. The token ratio is about 450 to 1, but against a sensible cached Haiku baseline the dollar saving is closer to **20 to 1**. The model also shows where effort pays. Twelve Sonnet calls make up 89% of the remaining cost, so tune draft length and redraft rate first. Sending all 1,000 signals to Haiku with no gate would add only $0.22 a day, so loosen that gate if you are missing good leads.

The estimate covers single calls at the identify stage and no agent loop. Run a loop only on leads the code lookups leave unresolved, capped at six turns. Suggested spending caps, checked against a Postgres ledger before each call, are $0.10 a lead, $1 a day and a $20 monthly workspace limit (*judgement*).

LLM spend then stops being the main running cost. Thirty web searches a day at $10 per 1,000 would cost $0.30, more than all the tokens. The Claude API has no free tier, and the minimum credit purchase is $5 ([Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)).

## Open feeds catch the moment, but the poster is often the wrong person

The obvious sources are mostly closed. Reddit reportedly stopped accepting new API requests on 31 October 2026 ([PPC Land](https://ppc.land/reddit-to-halt-public-data-api-access-in-march-2027-as-14-000-apps-register/)), and public access is due to end in March 2027 ([TechCrunch](https://techcrunch.com/2026/09/30/reddit-is-killing-rss-feeds-ending-public-api-access-because-of-ai-bots/)). Reddit's own pages could not be read, so those dates rest on news reports. TikTok's US terms ban automated extraction without written approval ([TikTok](https://www.tiktok.com/legal/page/us/terms-of-service/en)). Instagram's hashtag search returns no username ([Meta](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-hashtag/recent-media)).

YouTube is usable for one job only. Its policy bars building "a score that factors in likes, total views, or any other API Data" unless you pass an audit and win an exception ([YouTube](https://developers.google.com/youtube/terms/developer-policies)). Use it to look up a creator, never in the virality score. The same rule plausibly reaches a price calculated from YouTube view counts, so ask YouTube creators to state their typical views in the quote form (*judgement*).

| Source | Role | Watch out for |
|---|---|---|
| [Bluesky Jetstream](https://bsky.network/docs/jetstream/) | Main social feed; free, no login | About 3.5 GB a day, extrapolated from a 30-second sample |
| [GDELT raw files](http://data.gdeltproject.org/gdeltv2/lastupdate.txt) | News breadth, every 15 minutes | Its query API refused five of five test calls, so use the files |
| [Mastodon trends](https://docs.joinmastodon.org/methods/trends/) | Second social source | At most 20 tags per call |
| [Google Trends RSS](https://trends.google.com/trending/rss?geo=US) | Search confirmation | Undocumented; no terms found |
| [Wikipedia pageviews](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/) | Confirmation and decay | Lags the event |
| [X post counts](https://docs.x.com/x-api/getting-started/pricing) (optional) | Check on shortlisted stories | $0.005 a request, about $0.10 a day for 20 checks |

Bluesky does double duty. In a live sample, posts mentioning TikTok, Instagram or YouTube links ran at roughly 63,000 a day, extrapolated from only 22 posts in 30 seconds. Counting distinct authors who share the same video link gives a cross-platform signal without scraping those sites. **Moments that stay inside TikTok or Instagram remain invisible until someone shares a link or news covers them.** Show scraped TikTok and Instagram data only as recorded or synthetic fixtures, with the live adapter off by default.

### Score speed first, then require a second source

Speed is the best-supported early signal. On Facebook photo cascades, speed features beat every other group, and the most useful single one was the reshare rate late in the observed window ([Cheng et al.](https://arxiv.org/pdf/1403.4608)). Final size is much harder to call: the best Twitter model explained under half the variance ([Martin et al.](https://ar5iv.labs.arxiv.org/html/1602.01013)). Both studies are about a decade old.

```
score = 100 × (0.35 velocity + 0.25 acceleration + 0.25 breadth
               + 0.10 in Google Trends + 0.05 Wikipedia spike)
            × 0.5 ^ (days since peak / 6)

gate  = at least 2 independent sources more than 3 standard
        deviations above baseline, and at least 25 distinct authors
```

Velocity is how far the hourly count of distinct authors sits above that topic's own moving average. Acceleration compares the second half of the window with the first. Breadth is the share of sources that are spiking; count it over Bluesky, Mastodon and GDELT only, since search and Wikipedia have their own terms. **These weights are judgement and have not been back-tested.** The gate also has a cost: if news supplies the second source, you have no lead over mainstream coverage. Report precision and lead time together.

### The useful window is about a week

Brands do move this fast. Verizon's sponsored post with Jools Lebron ran on 19 August 2024, **14 to 17 days** after her first clip, a range that exists because sources date that clip differently ([Tubefilter](https://www.tubefilter.com/2024/08/20/tiktok-demure-jools-lebron-trend-brand-partners-verizon/amp/), [Wikiwand](https://www.wikiwand.com/en/articles/Jools_Lebron)). A small merchant contacted Haliey Welch within a day or two and had sold about 2,000 licensed hats by day 15 ([Rolling Stone](https://ca.rollingstone.com/culture/hawk-tuah-girl-has-already-sold-at-least-65000-worth-of-merch/)).

Across six cases the first commercial move came roughly 12 to 24 days after the first post or breakout. Those cases are known because they worked, and several dates rest on search extracts or a single outlet. One was a donation of toys by IKEA ([AOL](https://www.aol.com/news/ikea-donates-plush-toys-viral-190257668.html)) and another a music licence ([Bloomberg](https://www.bloomberg.com/news/articles/2024-05-24/is-looking-for-a-man-in-finance-the-song-of-summer)), so neither is a brand deal. In Wikipedia page views pulled for this research, four of five stories lost half their peak attention within 5 to 12 days; the fifth, a song, took 50 ([Wikimedia API](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/)). Aim for contact within seven days and a published video by about day 21 (*judgement*).

### Store the uploader, the subject and the rights holder separately

The "Ibiza Final Boss" clip came from a promoter's account, not from the man in it ([IBTimes UK](https://www.ibtimes.co.uk/what-ibiza-final-boss-real-identity-viral-star-unique-hat-fiery-dance-moves-revealed-1740361)). Welch's clip belonged to a street-interview channel. For the hippo Moo Deng, the zoo moved to register the trademark ([Bangkok Post](https://www.bangkokpost.com/thailand/general/2869726/zoo-to-trademark-moo-deng-the-hippo)). So the lead record needs three fields, each with a confidence value and an evidence link.

Code does most of the tracing. TikTok post IDs reveal creation time ([arXiv](https://arxiv.org/html/2504.13279v4)), captions carry credits, and news stories in the cluster usually supply a name. No published accuracy figure was found for automated original-poster detection, which makes your own labelled test set a real contribution. Escalate on checkable failures, such as an empty field or two sources that disagree, and not on the model's stated confidence.

## Code sets the price and a person presses send

Start with who is never contacted. The researchers' exclusion list (*judgement*, not a published standard) covers anyone who may be under 18; anything involving death, crime, health or humiliation; anyone filmed by a stranger who has not embraced the attention; and anyone who is unnamed. The system must never run face search. A study of the "Couch Guy" meme documents harassment and the threat of doxxing against people who never sought attention ([Oon](https://ijoc.org/index.php/ijoc/article/download/26373/5479/112127?inline=1)).

This list costs you speed. It would have held back an approach to Welch until she had publicly embraced the clip, although the merchant who called at once won that deal. Defend the trade openly: contacting the wrong person is the most expensive error in the pipeline.

### Email first, and only to published business addresses

No major platform reviewed offers an approved route for automated cold direct messages. Instagram lets an app message only people who wrote first ([Meta](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/messaging-api)), and X says the same and bans bulk messages ([X](https://docs.x.com/developer-guidelines.md)). Email works when an address is public. Among active US creators with at least 10,000 followers, about 59% on Instagram and 30% on YouTube list one, by a vendor's count ([Modash](https://www.modash.io/build/find-creators-public-email-api)). Expect less from one-off viral people.

The contact waterfall runs from the bio email, to the link-in-bio page, to a named manager, to a marketplace, to one paid lookup, and then stops. Hunter's free plan gives 50 credits a month and suits agency domains ([Hunter](https://hunter.io/pricing)). Influencers.club offers 10 free credits for creator handles ([Influencers.club](https://influencers.club/pricing/)).

US law permits cold email that follows CAN-SPAM, with penalties up to **$53,088 per message** ([FTC](https://www.ftc.gov/business-guidance/resources/can-spam-act-compliance-guide-business)). The UK bars unsolicited marketing email to individuals without consent ([legislation.gov.uk](https://www.legislation.gov.uk/uksi/2003/2426/regulation/22)), and Canada applies its own stricter consent test ([Gowling WLG](https://gowlingwlg.com/en/insights-resources/guides/2023/doing-business-in-canada-casl)). Put a country check in code: US proceeds, everything else goes to a person. For the demo, capture mail in Mailtrap Sandbox, whose free tier allows 50 test emails a month ([Mailtrap](https://mailtrap.io/pricing/)); five drafts a day would exhaust that in ten days. Avoid Resend for this use, because it forbids cold outreach outright ([Resend](https://resend.com/legal/acceptable-use)). This is design information, not legal advice.

### Sealed quotes for a group, one counteroffer for a single star

The bidding mechanism is *judgement*. When one brief suits several candidates, invite sealed quotes, publish the budget range, allow one counteroffer, and let a knapsack selection pick the best mix under the budget. When the person is unique, make a posted offer with one counter. Avoid an open reverse auction, which pushes inexperienced people to undercut each other. Do not call the auction "truthful" either, because paying each winner their own bid gives them a reason to overbid.

Keep the limit away from the model. In two workshop papers from one team, read here as abstracts, every LLM seller given its floor in the prompt eventually broke it, while sellers limited in code never did ([Computation Is Not Authorization](https://neurips.cc/virtual/2026/168216), [Persuadable Agents](https://neurips.cc/virtual/2026/176559)). Inbound email is also an attack route: one controlled study hijacked LLM email agents in **66.2%** of attempts ([arXiv](https://arxiv.org/html/2507.02699v1)).

The stage therefore splits in four. A model with no tools turns the email into a strict record. Code chooses accept, counter, reject or escalate. A model words that decision, and code checks every number in the text. A person approves, and a separate service holding the only mail credentials sends. The model may see the published range but never the internal cap for that deal.

```
base  = max(floor, expected_views / 1000 × target_CPM)
offer = base × (1 + usage% + exclusivity% + whitelisting%) + original_clip_licence
```

This formula is also *judgement*. With a $300 floor, 10,000 expected views and a $50 CPM, base is $500; three months of usage (+25%) and exclusivity (+50%) make it $875. Take expected views from the person's ordinary posts and not from the viral hit.

Published prices conflict, so keep them in configuration. Median completed deals ran from **$134 for creators under 10,000 followers to $517** for those between 250,000 and 1 million ([inBeat, citing OpenSponsorship](https://inbeat.agency/blog/influencer-marketing-benchmark-report)), while a vendor guide reaches $10,000 or more for a similar upper tier ([Later](https://later.com/blog/influencer-pricing-benchmarks-the-complete-2026-guide/)). Every one of these sources sells influencer services, and **no dataset of first deals for one-off viral people was found.**

### Closing takes two permissions and a disclosure

Going viral does not make a clip free to use. In *Griner v. King*, using the "Success Kid" meme for fundraising was not fair use ([US Copyright Office](https://www.copyright.gov/fair-use/summaries/Griner-v-King-104-F-4th-1-8th-Cir-2024.pdf)). California separately requires consent to use someone's likeness in advertising ([Civil Code 3344](https://california.public.law/codes/civil_code_section_3344)). Price the new video and the original clip as separate lines, since different people may own them.

Fill the term sheet from a fixed template, not with a model. Include the paid-partnership wording, because the FTC does not accept platform labels alone as sufficient ([FTC](https://www.ftc.gov/business-guidance/resources/ftcs-endorsement-guides-what-people-are-asking)). State that every offer is non-binding until both sides sign. A real deployment needs a lawyer for the template, for any existing clip and for anything outside the US.

## Ship a thin slice, then replace each guess with a number

The order below is *judgement*. It puts the riskiest unknown, whether open feeds see anything early, ahead of the polished parts. Start recording Bluesky on day one. The free live stream can only rewind a limited way, but Bluesky also offers a metered [archive replay](https://bsky.network/docs/jetstream-replay) that needs an API key, so older posts may be recoverable; how far back it reaches was not tested. The six past cases can be replayed only through news and Wikipedia data.

| Step | Build | Done when |
|---|---|---|
| 1 | One known case through all nine stages with stubs; start recording feeds | A lead record reaches the end |
| 2 | Clustering and score; replay the six cases through GDELT history | About 200 labelled pairs tuned; false alarms per day known |
| 3 | Screening, safety rules, identification | 20 to 50 labelled cases per model stage pass on every prompt change |
| 4 | Contact waterfall, drafts, Slack approval, Mailtrap | Nothing can send without approval; share of drafts approved unedited is logged |
| 5 | Simulated creators with hidden minimum prices; bidding | About 50 hostile replies cause zero limit breaches in the coded version |
| 6 | HubSpot sync, dbt funnel, dashboard, MCP server, all-LLM baseline run | The modelled cost table is replaced with logged figures |

The 20 to 50 case range follows Anthropic's evaluation guidance ([Anthropic](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)). In step 5, run the same hostile replies against a prompt-only agent, because the contrast is your best demo. In step 6, take care with the baseline: at the assumed ratios, 20 random signals would yield no drafts at all. Measure tokens per stage on chosen examples and multiply by your logged funnel. If time runs short, cut the MCP server and Clay first. For HubSpot, use a free developer test account, which expires after 90 days without API calls ([HubSpot](https://developers.hubspot.com/docs/getting-started/account-types)). Older tutorials rely on legacy private apps, which can no longer be created; use a Service Key instead, or a full app if you need webhooks ([HubSpot changelog](https://developers.hubspot.com/changelog/legacy-private-app-creation-sunset)). The free tier allows 100 API calls per 10 seconds and 250,000 a day ([HubSpot limits](https://developers.hubspot.com/docs/developer-tooling/platform/usage-guidelines)).

**Report what you can prove without contacting strangers.** That means hours from detection to approved draft, detection lead over news, identification fill rate and accuracy, cost per qualified lead, and limit breaches under attack. Do not benchmark against published creator reply rates. They run from 5% to 80%, mostly without a method ([InfluencerFee](https://influencerfee.com/blog/influencer-outreach-strategy/), [Favikon](https://www.favikon.com/blog/how-to-do-influencer-outreach-templates-and-tips-that-actually-get-replies)).

### Options considered and rejected

| Option | Why not here |
|---|---|
| Semantic caching | Loose matching returned wrong answers on 11% to 34% of requests, though its authors say noisy labels overstate this ([arXiv](https://arxiv.org/abs/2611.40702)); every lead is new anyway |
| Batch API on live leads | Half price, but it can take 24 hours ([Claude docs](https://platform.claude.com/docs/en/build-with-claude/batch-processing)); use it for evals |
| MCP inside the pipeline | About 420 tokens per tool on every request, derived from one vendor test ([OpenRouter](https://openrouter.ai/blog/insights/mcp-vs-cli-vs-skills)); direct API calls cost none |
| Fine-tuned local classifier | Matched or beat large models on three of four benchmarks ([arXiv](https://arxiv.org/html/2602.06370)), but Haiku screening costs about a cent a day (modelled) |
| Temporal | Strongest durability, heavier to run; LangGraph's checkpoints and pauses are enough |
| Self-hosted Langfuse | Needs 16 GiB of memory ([Langfuse](https://langfuse.com/self-hosting/deployment/docker-compose)); Phoenix runs as one container ([Phoenix](https://github.com/Arize-ai/phoenix)) |

## Conclusion

The part of the idea that sounds most impressive, many agents thinking at once, is the part the evidence supports least. The parts that sound dull carry the project: a score you can defend, an identity check with a known error rate, and a spending limit no email can talk its way past. Those parts also outlive the premise. Replace viral clips with funding rounds and the same system becomes an ordinary B2B signal pipeline.

Two unknowns decide how strong the result is, and only building will settle them: whether open feeds beat the news at all, and how often code can name the right person. If the replay shows no lead over news, keep the result and publish it. The project still stands on identification and negotiation. One small brand using the shortlist each week would strengthen it more than any further agent.
