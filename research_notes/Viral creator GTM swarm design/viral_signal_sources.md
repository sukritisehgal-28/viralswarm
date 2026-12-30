# Viral signal sources, detection maths and proof cases

All pages and endpoints checked 29 December 2026 unless stated. How each fact was checked:
- **[live]** = I called the public endpoint myself, no key, no sign-up.
- **[official]** = read on the provider's own page.
- **[secondary]** = news, blog or search extract only; the primary page was blocked or not opened.

## Which sources can a solo developer use, and on what terms?

### Takeaway
Most "obvious" sources are closed or unsuitable. Reddit stopped taking new API requests on 31 Oct 2026, Tenor's API is dead, TikTok and Instagram have no usable official discovery route, Google News RSS bars this use, and YouTube forbids building a score from its data. The realistic free set is Bluesky, GDELT raw files, Mastodon trends, Google Trends RSS and Wikipedia pageviews, with X's paid counts call as an on-demand check.

### Cited Findings

**Comparison table**

| Source | Access and price | Limits | Terms that matter | Verdict |
|---|---|---|---|---|
| **Bluesky Jetstream** | Free public WebSocket, no auth for the live tail [official] ([docs](https://bsky.network/docs/jetstream/)) | 100 collections and 10,000 accounts per subscription; bounded replay, length not stated ([docs](https://bsky.network/docs/jetstream/)) | Commercial use of Bluesky *trademarks* needs permission [secondary] ([policy](https://bsky.social/about/support/trademarks)) | **Use: primary** |
| **Bluesky getTrends** | Free, no key [live] ([endpoint](https://public.api.bsky.app/xrpc/app.bsky.unspecced.getTrends?limit=3)) | Not documented | Returns topic, start time, post count, status (e.g. "cooling"), category, key accounts | **Use: cheap seed list** |
| **GDELT raw files** | Free files, 15-minute batches [live] ([lastupdate.txt](http://data.gdeltproject.org/gdeltv2/lastupdate.txt)) | Latest knowledge-graph file was 2.9 MB zipped [live] | Free commercial use with citation [secondary] ([blog quoting terms](https://apiserpent.com/blog/gdelt-vs-google-news-api)) | **Use: news breadth** |
| **GDELT DOC API** | Free, no key; rolling 3 months, 65 languages [official] ([GDELT](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/)) | One request per 5 seconds; **5 of 5 test calls returned 429**, even when spaced 6 s or more [live] ([endpoint](https://api.gdeltproject.org/api/v2/doc/doc?query=%22viral%20video%22&mode=artlist&format=json&timespan=1h)) | As above | Do not depend on it |
| **Wikipedia pageviews** | Free, no key [live] ([example](https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/Moo_Deng/daily/20240905/20240920)) | 200 requests/min with a compliant User-Agent, 10/min without; new in 2026 [official] ([limits](https://www.mediawiki.org/wiki/Wikimedia_APIs/Rate_limits)) | Data is CC0; User-Agent with contact info required [official] ([policy](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/access-policy.html)) | **Use: confirmation and decay** |
| **Mastodon trends** | Free, no auth for tags, statuses, links [official] ([docs](https://docs.joinmastodon.org/methods/trends/)); works on mastodon.social [live] | Max 20 tags, 40 statuses, 20 links per call | Per-day `uses` and `accounts` counts. mastodon.social's terms were changed to bar AI training [secondary] ([The Register](https://www.theregister.com/2025/06/18/mastodon_says_no_to_ai/)) | **Use: second social source** |
| **Google Trends RSS** | Free, no key [live] ([feed](https://trends.google.com/trending/rss?geo=US)) | 10 items at test time; mostly sport and celebrity | Undocumented feed; no terms found. Gives approximate traffic, start time and linked news stories | **Use: search confirmation** |
| **Google Trends API** | Still **alpha**, by application [official] ([Google](https://developers.google.com/search/apis/trends)) | Quota and price not published | 5-year rolling window, daily and coarser, consistently scaled | Apply; do not depend on it |
| **X API** | Pay-per-use credits, no free tier listed [official] ([pricing](https://docs.x.com/x-api/getting-started/pricing)) | $0.005 per post read, $0.010 per user, $0.005 per recent-counts request, $0.010 per trends request; 3M post reads/month cap | Must sync deletions; content cannot promote a product without consent; linking X identities to outside identifiers generally needs opt-in [official] ([policy](https://docs.x.com/developer-terms/policy)) | **Optional: counts only, on shortlisted candidates** |
| **YouTube Data API v3** | Free [official] ([quota](https://developers.google.com/youtube/v3/determine_quota_cost)) | Search has its own bucket of **100 calls/day**; 10,000 units/day for everything else | **No derived metrics or scores** unless audited; 30-day storage cap (details below) | **Enrichment only, never in the score** |
| **Reddit Data API** | **Closed to new requests since 31 Oct 2026**; public access ends March 2027 [secondary] ([PPC Land](https://ppc.land/reddit-to-halt-public-data-api-access-in-march-2027-as-14-000-apps-register/)) | n/a | Partners with written agreements are exempt | **Drop** |
| **TikTok Research API** | Academic and non-profit only, "independent of commercial interests" [official] ([TikTok](https://developers.tiktok.com/products/research-api/)) | Not stated on that page | Non-commercial | Not eligible |
| **TikTok Display API** | Returns a TikTok user's profile and recent videos through two scopes [official] ([docs](https://developers.tiktok.com/doc/display-api-overview)) | n/a | No search or trends endpoint | Only after a creator opts in |
| **TikTok Creative Center** | Web tool; log-in is the first step [secondary] ([TikTok help](https://ads.tiktok.com/help/article/how-to-use-trends)) | No official trends API found; the official popular-tracks endpoint covers songs only ([docs](https://developers.tiktok.com/doc/content-posting-api-reference-get-popular-tracks)) | Automated extraction barred by TikTok's terms (next section) | Manual look-ups only |
| **Instagram hashtag search** | Free; needs App Review **and** business verification [official] ([Meta](https://developers.facebook.com/docs/features-reference/instagram-public-content-access)) | 30 unique hashtags per 7 days ([Meta](https://developers.facebook.com/docs/instagram-platform/instagram-api-with-facebook-login/hashtag-search)); last 24 h only, 50 per page, **no username field** ([Meta](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-hashtag/recent-media)) | Allowed uses are hashtag campaigns, brand sentiment, contests, support | Poor fit for discovery |
| **Instagram Business Discovery** | Free; look-up by username [official] ([Meta](https://developers.facebook.com/docs/instagram-platform/instagram-api-with-facebook-login/business-discovery)) | Professional accounts only; follower, like, comment and view counts | `view_count` mixes paid and organic | Good for creator baseline once a handle is known |
| **Google News RSS** | Works without a key [live] ([feed](https://news.google.com/rss/search?q=%22went+viral%22+when:1d&hl=en-US&gl=US&ceid=US:en)) | 46 items for "went viral", past day | The feed itself says it is only for "personal, non-commercial use" in a feed reader; other use is prohibited | **Avoid**; GDELT replaces it |
| **NewsAPI** | Free developer plan; $449/month Business [official] ([pricing](https://newsapi.org/pricing)) | 100 requests/day, 24 h delay | Free plan barred from staging or production, "including internally" | Avoid |
| **GNews** | Free plan; paid from $49/month [official] ([pricing](https://gnews.io/pricing)) | 100 requests/day, 12 h delay | Free plan is non-commercial | Avoid |
| **Hacker News** | Free, no rate limit [official] ([docs](https://github.com/HackerNews/API)) | None | MIT-licensed repo | Easy, but wrong audience for memes |
| **Know Your Meme** | News RSS works [live] ([feed](https://knowyourmeme.com/newsfeed.rss)) | n/a | 2014 terms bar unauthorised access and aggregation, including through RSS; API needs written consent [secondary] ([terms](https://knowyourmeme.com/terms-of-service)) | Manual reference, or ask permission |
| **Imgflip** | Free `get_memes`; premium $9.99/month [official] ([docs](https://imgflip.com/api)) | 100 templates ranked by captions in the last 30 days | n/a | Too slow for early detection |
| **Tenor** | **API shut down 30 June 2026** [secondary] ([9to5Google](https://9to5google.com/2026/06/30/google-tenor-api-gif-updates/)); no new clients since January 2026 [official] ([Google](https://developers.google.com/tenor/guides/quickstart)) | n/a | n/a | Dead |
| **Giphy** | Free beta key; production price not public [secondary] ([Giphy](https://support.giphy.com/hc/en-us/articles/360035527611-What-is-the-beta-key-What-can-I-do-with-the-beta-key)) | 100 calls/hour on beta | Production needs approval | Skip |

**YouTube: the rule that changes the design**
- Clients must not "access or use API Data to create new or derived data or metrics", and the policy names "a score that factors in likes, total views, or any other API Data" as not permitted (page updated 6 Nov 2026) — [YouTube Developer Policies](https://developers.google.com/youtube/terms/developer-policies)
- Since 1 June 2026, audited developers with an analytics use case can apply for an exception — [YouTube Developer Policies, section L](https://developers.google.com/youtube/terms/developer-policies). It allows custom channel scores and 36-month storage of statistics — [Derived metrics policy](https://developers.google.com/youtube/terms/derived-metrics-policy)
- Without that, public statistics may be stored for at most 30 days — [YouTube Developer Policies](https://developers.google.com/youtube/terms/developer-policies)
- The `mostPopular` chart has covered only Music, Movies and Gaming since July 2025. View counting changed on 27 Aug 2026 (a view counts when playback begins) and on 16 Nov 2026 (co-views added), so view series have breaks — [Revision history](https://developers.google.com/youtube/v3/revision_history)
- Older tutorials that quote 100 units per search are out of date; search moved to its own bucket on 1 June 2026 — [Revision history](https://developers.google.com/youtube/v3/revision_history)

**Reddit: timeline**
- RSS ended 13 Nov 2026, with no replacement for non-moderators; researchers, social listening tools and AI products will need commercial deals — [TechCrunch, 30 Sep 2026](https://techcrunch.com/2026/09/30/reddit-is-killing-rss-feeds-ending-public-api-access-because-of-ai-bots/)
- Unauthenticated `.json` endpoints were shut around June 2026 — [PPC Land](https://ppc.land/reddit-to-halt-public-data-api-access-in-march-2027-as-14-000-apps-register/)
- My test agrees: `r/all/rising.rss` returned 404 and `rising.json` returned 403 [live] — [Reddit](https://www.reddit.com/r/all/rising.rss)

**Bluesky: measured volume [live]**
- A 30-second sample of new posts on the older (v1) endpoint gave about 75 posts/s and 40 KB/s, or roughly 3.5 GB/day — [Jetstream v1 endpoint](https://bsky.network/docs/jetstream/)
- 22 posts in that sample mentioned a TikTok, YouTube or Instagram link, which extrapolates to about 63,000 a day — [same endpoint](https://bsky.network/docs/jetstream/)

### Inferences
- **Suggested six:** Bluesky (Jetstream plus getTrends), GDELT raw files, Mastodon trends, Google Trends RSS, Wikipedia pageviews, and X recent-counts as a paid check. The first five cost nothing.
- X cost is small if used only on a shortlist: 20 candidates a day, one counts call each, is about $0.10/day.
- Bluesky doubles as a **legal index of TikTok, Instagram and YouTube links**. Counting distinct authors who share the same video URL gives a cross-platform signal without scraping those sites.
- The real weakness is blindness to moments that stay inside TikTok or Instagram. They become visible only once people share links or news covers them. The project should say this openly.
- Keep each source behind an adapter with an on/off switch. Reddit, Tenor and YouTube all changed materially within 2026.

### Gaps
- Reddit's own announcement and API wiki returned 403, so dates rest on several agreeing news reports.
- GDELT's official terms page now redirects to a page without terms. GDELT also says API users seeing errors should use its web n-grams while it migrates systems ([GDELT](https://blog.gdeltproject.org/data-tools/)).
- The `unspecced` label on Bluesky's trends endpoint suggests it may change without notice; I found no stability promise. Its developer guidelines page returned no text.
- X's policy page does not mention AI training. The separate Developer Agreement was not checked.
- My v2 Jetstream sample is not reported because I used the v1 filter name on it.

## Which third-party scrapers cover TikTok and Instagram, at what price and risk?

### Takeaway
Several providers cover both for about $1 to $3 per 1,000 records, and Bright Data's free tier (5,000 records a month) is the most generous for a demo. TikTok's current terms explicitly ban automated extraction, so treat this as an optional, switched-off-by-default adapter.

### Cited Findings

| Provider | Free allowance | Paid price | Covers |
|---|---|---|---|
| [Bright Data](https://brightdata.com/pricing/web-scraper) | 5,000 records/month, no card | $1.50 per 1,000; Scale plan $499/month | Social coverage not listed on the pricing page |
| [Apify platform](https://apify.com/pricing) | $5 usage/month, no rollover | Starter $19/month, Scale $199/month | Marketplace of scrapers |
| [Apify TikTok scraper](https://apify.com/clockworks/tiktok-scraper) | From the $5 | From $1.70 per 1,000 (lowest rate); date and popularity filters cost extra | Views, likes, shares, author, followers, music, hashtags |
| [Apify Instagram scraper](https://apify.com/apify/instagram-scraper) | From the $5 | $2.70 per 1,000 on Free, down to $1.50 on Business | Posts, reels, play counts, owner, followers |
| [ScrapeCreators](https://scrapecreators.com/pricing) | 100 credits | $47 for 25,000 credits, no expiry; most calls cost 1 credit | TikTok, Instagram, YouTube, X, Reddit, Threads and more |
| [EnsembleData](https://ensembledata.com/pricing) | 50 units/day | $100/month for 1,500 units/day | TikTok, Instagram, YouTube, Threads, Reddit, Twitch, X, Snapchat |

**Legal and terms risk**
- TikTok's US terms (updated 15 July 2026) bar users from acting to "scrape, crawl, export or otherwise extract any data or content in any form, for any purpose" by automated means without written approval — [TikTok Terms](https://www.tiktok.com/legal/page/us/terms-of-service/en)
- In *Meta v. Bright Data* (23 Jan 2024) the court granted Bright Data summary judgment on contract, finding Meta's terms did not cover logged-off scraping of public data [secondary] — [Farella Braun + Martel](https://www.fbm.com/alex-reese/publications/major-decision-affects-law-of-scraping-and-online-data-collection-meta-platforms-v-bright-data/)
- Google's copyright-based case against SerpApi was dismissed in July 2026 and again later in 2026, with leave to amend [secondary] — [Search Engine Roundtable](https://www.seroundtable.com/google-loses-again-against-serpapi-42508.html)
- Reddit sued SerpApi, Oxylabs, AWMProxy and Perplexity on 22 Oct 2025 [secondary] — [PPC Land](https://ppc.land/reddit-to-halt-public-data-api-access-in-march-2027-as-14-000-apps-register/)
- Apify's own page warns that results may contain personal data protected by the GDPR — [Apify](https://apify.com/clockworks/tiktok-scraper)

### Inferences
- $5 of Apify credit buys at most about 1,850 Instagram results a month at the free-plan rate. That is enough to verify a shortlist, not to discover trends.
- US case law is fairly favourable to logged-out scraping of public data, but it is fact-specific and does not cancel a platform's right to block, or privacy law. This is not legal advice.
- Safest demo: use recorded or synthetic TikTok and Instagram fixtures, and show the live scraper as a documented adapter that is off by default.

### Gaps
- Apify's TikTok price on the free plan was not shown; only the "from" price.
- I did not read the court opinions themselves.

## Which algorithms detect bursts cheaply, what predicts virality, and how long is the window?

### Takeaway
Speed is the best early signal and simple counting captures it, so an EWMA z-score on distinct authors plus a cross-source gate is enough. Final size is inherently hard to predict. In three cases measured (Lebron, Moo Deng, Punch), attention peaked about 18 to 21 days after the first post or breakout, then halved within 5 to 12 days, so outreach should happen in the first week.

### Cited Findings

**What predicts growth**
- On Facebook photo reshares, a model predicting whether a cascade would double reached 79.5% accuracy (AUC 0.877) against 50% for guessing. Speed features beat every other group and came within 0.025 of using everything — [Cheng et al. 2014](https://arxiv.org/pdf/1403.4608)
- The single best feature was the reshare rate in the **second half** of the observed window (73% alone). Early breadth beat depth, and content features lost importance as more reshares were seen — [Cheng et al. 2014](https://arxiv.org/pdf/1403.4608)
- On Twitter, the best model explained under half of the variance in cascade size (R² about 0.48). The author's past success did nearly all the work; content features added almost nothing — [Martin et al. 2016](https://ar5iv.labs.arxiv.org/html/1602.01013)
- Only about 1 in 4,000 Twitter cascades reached 100 adopters. Even the largest were mostly driven by big broadcasts, and size barely correlated with structural virality (0.2 for news, about zero for pictures and videos) — [Goel et al. 2016](https://5harad.com/papers/twiral.pdf)
- An MIT method flagged Twitter trends with about 95% accuracy, on average 1.5 hours early, with a 4% false-positive rate. The test set was small: 200 trending and 200 non-trending topics [secondary] — [MIT News](https://news.mit.edu/2012/predicting-twitter-trending-topics-1101)

**Method options**

| Method | Cost | Use here |
|---|---|---|
| EWMA z-score on hourly counts | Two stored numbers per key | Default detector |
| Kleinberg two-state bursts | Light; used as a baseline in [Takahashi et al.](https://arxiv.org/pdf/1110.2899), which notes the keyword must be known in advance | Nightly check of burst start and end |
| Mention-anomaly detection | Light; built on mention counts ([MABED](https://arxiv.org/pdf/1505.05657)) | Optional, for finding unknown topics |
| Structural virality | Needs the full reshare tree | **Skip**: weak link to size, and the data is not available |
| Engagement vs creator baseline | One look-up per creator | Strong idea, but cannot use YouTube numbers |

**How fast attention fades**
- The median tweet collects half its impressions in about 80 minutes; about 95% see no relevant impressions after 24 hours — [Pfeffer et al. 2023](https://arxiv.org/abs/2302.09654)
- Average time a hashtag stayed in Twitter's top 50 fell from 17.5 hours (2013) to 11.9 hours (2016) — [Lorenz-Spreen et al. 2019](https://www.nature.com/articles/s41467-019-09311-w)
- One industry series puts 2026 post half-life at 52 minutes on X, 86 on Facebook and 18.3 hours on Instagram [secondary, blended from other sources] — [Graffius](https://scottgraffius.com/blog/files/tag-half-life-of-social-media.html)

**My measurement: story-level decay from English Wikipedia pageviews [live]** ([API](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/))

| Story | Article created | Peak day | Days for the 7-day average to halve | Days to fall to a tenth |
|---|---|---|---|---|
| Jools Lebron | 20 Aug 2024 | 25 Aug 2024 (first wave) | 5 | 25 |
| Punch the monkey | 18 Feb 2026 | 26 Feb 2026 | 6 | 38 |
| Pesto the penguin | 16 Sep 2024 | 11 Oct 2024 | 6 | 49 |
| Moo Deng | 12 Sep 2024 | 30 Sep 2024 | 12 | 51 |
| "Man in Finance" song | 21 May 2024 | 22 May 2024 | 50 | 136 |

- Days are counted from the peak of the 7-day average, not from the first post. The song is an outlier, probably because it had a commercial release.

### Inferences

**Proposed score** (weights are my judgement and must be tuned)

For each story cluster `c`, source `s` and hour `t`, let `x` = distinct authors or outlets.

```
y      = log(1 + x)
mean   = EWMA(y),  var = EWMVar(y)          # alpha about 0.1, update only when not bursting
z_s    = (y - mean) / sqrt(var + 0.25)      # floor stops tiny counts exploding
V      = clip(max_s z_s / 6, 0, 1)          # velocity
A      = clip(log2(rate_2nd_half / rate_1st_half) / 2, 0, 1)   # acceleration
B      = (sources with z_s > 3) / (sources polled)             # breadth
S      = 1 if in Google Trends RSS, else 0
W      = clip(z_wikipedia / 6, 0, 1)        # late confirmation

score  = 100 * (0.35 V + 0.25 A + 0.25 B + 0.10 S + 0.05 W) * 0.5^(days_since_peak / 6)
GATE   : at least 2 independent sources with z > 3, and at least 25 distinct authors
```

- V and A carry most weight because speed, especially late-window speed, was the strongest predictor. B stands in for spread. The 6-day half-life matches three of the five measured cases.
- Before a peak is reached, set `days_since_peak` to 0.
- New names have no history. Seed them with the average baseline of all keys at that source.
- Count **distinct authors, not posts**, to blunt spam and bots.
- Only clusters that pass the gate should reach an LLM. That is where the token saving comes from.
- **Wikipedia is late.** For Lebron (20 Aug vs 19 Aug) and Punch (18 Feb vs 17 Feb) the article was created *after* the first brand move, and Haliey Welch's page shows no views until 5 July 2024, after her licensed hats were on sale. Use it to confirm and to measure decay, not to detect.
- **Brand window:** contact within days 1 to 7 of breakout, publish by about day 21. After roughly a month most stories measured were well past half of peak.

### Gaps
- No head-to-head of EWMA against Kleinberg on 2024 to 2026 data was found.
- No validated threshold was found for "N times the creator's normal views". Any multiple, such as 5x or 10x, is a convention to be tuned.
- Wikipedia is a proxy: English only, news-driven, and page renames can hide early views (visible for Punch and Pesto).
- The formula has not been back-tested. Replaying the six cases below through GDELT's historical files would do it.

## How can one story be clustered across platforms without LLM calls?

### Takeaway
Use a ladder from cheapest to dearest: exact URL match, SimHash, small local embeddings, then perceptual hashing for images. Each step has published settings to start from, and all run on a laptop CPU.

### Cited Findings
- **SimHash:** 64-bit fingerprints with a Hamming threshold of 3 are the commonly cited setting, attributed to Google's web-crawl work — [Impact of Main Content Extraction on Near-Duplicate Detection](https://arxiv.org/pdf/2111.10864)
- **Embeddings:** all-MiniLM-L6-v2 gives 384-dimension vectors, is Apache-2.0 licensed, and truncates text beyond 256 word pieces — [model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)
- **HDBSCAN:** needs no preset cluster count and beat K-Means and agglomerative clustering in one news topic-tracking study [secondary] — [arXiv 2112.06166](https://arxiv.org/pdf/2112.06166)
- Batch HDBSCAN reloads every embedding on each run. A 2026 paper compares it with online methods (DBSTREAM, DenStream) using MiniLM on news and Telegram [secondary] — [arXiv 2601.20680](https://arxiv.org/html/2601.20680v2)
- Texts on the same topic are not always the same story, which is a known trap for embedding clusters [secondary] — [arXiv 2508.08272](https://arxiv.org/html/2508.08272v1)
- **Images:** a study of 160 million images ([abstract](https://arxiv.org/abs/1805.12512)) used pHash plus DBSCAN with a Hamming threshold of 8, matched clusters to Know Your Meme galleries, and measured 89% clustering accuracy — [Zannettou et al. 2018](https://ar5iv.labs.arxiv.org/html/1805.12512)

### Inferences

| Step | Method | Starting setting |
|---|---|---|
| 1 | Normalise URLs, resolve short links, extract the video ID | Exact match |
| 2 | SimHash on headline plus first paragraph (syndicated news) | 64-bit, distance 3 or less |
| 3 | MinHash with LSH on word shingles (edited copies) | Jaccard about 0.7 (my starting guess) |
| 4 | MiniLM vector against live cluster centres, within 72 h | Cosine about 0.6 to 0.7 (my starting guess), plus one shared name or hashtag |
| 5 | pHash on thumbnails and key frames | Distance 8 or less |
| 6 | Nightly HDBSCAN to merge or split clusters | Minimum cluster size 5 |

- Requiring a shared name or hashtag at step 4 is the cheapest guard against merging two stories on one topic.
- Social posts are too short for SimHash. Rely on shared URLs, hashtags and embeddings there.
- For non-English stories such as Moo Deng or Punch, use a multilingual MiniLM variant; the default model is tagged English.

### Gaps
- No published cosine or Jaccard threshold was found for matching short social posts to news. Label about 200 pairs by hand and tune.
- pHash is weak against cropping, overlays and mirroring, which are common in reposts. I did not find a benchmark on short-video reposts.

## How can the original creator be traced, as opposed to reposters and aggregators?

### Takeaway
Rank candidate posts by creation time and credit links, then resolve **who actually holds the rights**. In the proof cases the account that posted the clip was often not the person in it, so "first uploader" alone would send the offer to the wrong party.

### Cited Findings
- **TikTok:** a post's creation time can be read from its ID — [Just Another Hour on TikTok](https://arxiv.org/html/2504.13279v4)
- **Instagram:** IDs carry a 41-bit timestamp — [Snowflake ID](https://en.wikipedia.org/wiki/Snowflake_ID)
- **TikTok oEmbed** works without a key, but my test returned only the embed code and video ID, no author name [live] — [endpoint](https://www.tiktok.com/oembed?url=https://www.tiktok.com/@scout2015/video/6718335390845095173)
- **YouTube** channel feeds work without a key and give upload times and channel names [live] — [example feed](https://www.youtube.com/feeds/videos.xml?channel_id=UC_x5XG1OV2P6uZZ5FSM9Ttw)
- Instagram labels reposts with a link to the original creator and removes aggregators from recommendations — [Instagram Creators](https://creators.instagram.com/blog/rewarding-original-creators-on-instagram). This was extended to photos and carousels on 30 Apr 2026 [secondary] — [PetaPixel](https://petapixel.com/2026/04/30/new-instagram-policies-target-reposted-content/)
- **Uploader is not subject:** the Ibiza Final Boss clip came from the promoter account @zerosixwestibiza, not Jack Kay [secondary] — [IBTimes UK](https://www.ibtimes.co.uk/what-ibiza-final-boss-real-identity-viral-star-unique-hat-fiery-dance-moves-revealed-1740361)
- The Hawk Tuah clip was a Tim & Dee TV street interview, and that channel's shop sold its own unlicensed merchandise — [Rolling Stone](https://ca.rollingstone.com/culture/hawk-tuah-girl-has-already-sold-at-least-65000-worth-of-merch/)
- **Animals:** the zoo holds the rights. Khao Kheow Open Zoo moved to trademark Moo Deng — [Bangkok Post](https://www.bangkokpost.com/thailand/general/2869726/zoo-to-trademark-moo-deng-the-hippo)

### Inferences

**Tracing steps, all deterministic**
1. Gather every video URL in the cluster and decode creation time from the ID.
2. Take the earliest, then look for an earlier one through credits in captions ("via", "cr:", "@handle"), stitch or duet links and repost labels.
3. Score each account for aggregator traits: "daily", "memes" or "clips" in the name, many unrelated subjects, frequent "DM for credit", high posting rate.
4. Pull names from news coverage in the cluster. Outlets usually name the person within days.
5. Output three separate fields: **uploader**, **subject**, **rights holder or representative**, each with a confidence value and evidence link.

- Use one short LLM call only when steps 1 to 4 disagree.
- Send anything below a confidence threshold to a human before outreach. Contacting the wrong person is the costliest error in this pipeline.
- Exclude likely minors and people who went viral through distress or mockery.

### Gaps
- No tested accuracy figure was found for automated original-poster detection on short video.
- "Earliest seen" is only the earliest *in your data*. Deleted originals and private accounts are invisible.
- I found no TikTok rule on crediting originals.

## Do real cases show brands moving quickly on ordinary people and animals?

### Takeaway
Yes. Across six cases, the first commercial move came roughly 12 to 24 days after the first post or breakout. These are well-known successes, so they show what is possible, not what is typical.

### Cited Findings

| Case | First post | First commercial move | Gap |
|---|---|---|---|
| **Jools Lebron**, "very demure" (2024) | 5 Aug ([Tubefilter](https://www.tubefilter.com/2024/08/20/tiktok-demure-jools-lebron-trend-brand-partners-verizon/amp/)); other coverage says 2 Aug ([Wikiwand](https://www.wikiwand.com/en/articles/Jools_Lebron)) | **19 Aug**: Verizon sponsored post, her first, put together "in just days"; Lyft collaboration the same day ([Tubefilter](https://www.tubefilter.com/2024/08/20/tiktok-demure-jools-lebron-trend-brand-partners-verizon/amp/)) | **14 to 17 days** |
| **Haliey Welch**, "Hawk Tuah" (2024) | 11 June interview ([Rolling Stone](https://ca.rollingstone.com/culture/hawk-tuah-girl-has-already-sold-at-least-65000-worth-of-merch/)) | Fathead Threads contacted her "a day or two" after it took off; just over 2,000 licensed hats (at least $65,000) sold **by 26 June** ([Rolling Stone](https://ca.rollingstone.com/culture/hawk-tuah-girl-has-already-sold-at-least-65000-worth-of-merch/)) | **15 days or less** |
| **Moo Deng**, pygmy hippo (2024) | First TikTok clip late July ([Khaosod](https://www.khaosodenglish.com/life/socialmedia/2024/09/30/moo-deng-decoding-a-viral-sensation-the-rise-of-a-hippo-celebrity/)); global breakout about 12 Sep (Wikipedia article created) | **25 Sep**: Nanyang sandals with the zoo's parent body ([Khaosod](https://www.khaosodenglish.com/news/business/2024/09/25/nanyang-launches-moo-deng-inspired-sandals-to-boost-business/amp/)); **17 Oct**: Garena Free Fire ([Pattaya News](https://thepattayanews.com/2024/10/17/moo-deng-to-be-featured-in-online-game/)) | **About 13 days from breakout**, about 2 months from first clip |
| **Jack Kay**, "Ibiza Final Boss" (2025) | 3 Aug ([IBTimes UK](https://www.ibtimes.co.uk/what-ibiza-final-boss-real-identity-viral-star-unique-hat-fiery-dance-moves-revealed-1740361)) | Signed to Neon Management about 7 Aug ([The Tab](https://thetab.com/2025/08/13/from-meme-to-millionaire-inside-ibiza-final-boss-wild-life-since-going-viral-on-tiktok)); boohooMAN T-shirt deal reported **by 21 Aug** ([La Voz de Ibiza](https://lavozdeibiza.com/?p=115189)) | **18 days or less** (agency: 4) |
| **Punch**, macaque with an IKEA plush (2026) | 5 Feb zoo post ([Time Out Tokyo](https://www.timeout.com/tokyo/news/japans-punch-the-monkey-saga-a-timeline-030626)) | **17 Feb**: IKEA Japan's president visited with donated toys ([AOL](https://www.aol.com/news/ikea-donates-plush-toys-viral-190257668.html)). The toy then sold out ([Global News](https://globalnews.ca/news/11688772/punch-the-monkey-stuffed-orangutan-ikea-sold-out)) | **12 days** (donation and marketing, not a paid deal) |
| **Megan Boni**, "Man in Finance" (2024) | 30 Apr ([Stereogum](https://stereogum.com/2264968/man-in-finance-tiktoker-who-joked-that-shed-made-the-song-of-the-summer-gets-a-major-label-deal/news)) | Universal Music deal reported **by 24 May** ([Bloomberg](https://www.bloomberg.com/news/articles/2024-05-24/is-looking-for-a-man-in-finance-the-song-of-summer)) | **24 days or less** (music licence, not a brand) |

**How checked:** I opened the Tubefilter, Rolling Stone, Time Out, The Tab, La Voz de Ibiza and AOL pages. The other case links were read as search extracts only.

**Useful detail**
- Khao Kheow Open Zoo reportedly earned over 12 million baht in three weeks — [SAYS](https://says.com/my/fun/moo-deng-the-baby-hippo-has-already-brought-in-rm1-5-million-for-thailand-zoo)
- Outsiders filed trademark applications on Lebron's phrase before she did — [PBS](https://www.pbs.org/newshour/nation/tiktok-creator-jools-files-very-demure-very-mindful-trademark-application)
- Kay later threatened legal action over a club advert that used his likeness — [Mixmag](https://mixmag.net/read/ibiza-final-boss-threatens-legal-action-scottish-club-promotional-advert-news)

**Risk cases**
- A rights group criticised Punch's treatment while he was viral — [CTV News](https://www.ctvnews.ca/climate-and-environment/article/rights-group-slams-treatment-of-viral-japanese-monkey/). He died in December 2026 [secondary] — [Merca2.0](https://www.merca20.com/ikea-japan-says-goodbye-to-punch-the-monkey-and-thanks-the-keepers-who-raised-him/)
- Page views for "Hawk tuah" on Wikipedia peaked on 6 Dec 2024, six months after the clip, at 78,001 a day [live] — [Wikimedia API](https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/Hawk_tuah/daily/20240610/20241231)

### Inferences
- The strongest proof for the pitch is **Lebron and Verizon**: ordinary person, dated first post, dated first paid post, about two weeks apart.
- The small merchant won the Welch deal by calling within a day or two. That is the project's premise in one example: speed beat size.
- Agencies move faster than brands (Kay had one in about 4 days). After the first week the contact is likely to be a manager, so the lead record needs a "representative" field.
- Punch shows two things: a brand can win without a paid deal if its product is already in the story, and animal stories need a welfare check first.
- A second attention peak can be bad news. The scorer should re-check sentiment before outreach, not only volume.

### Gaps
- Selection bias: these cases are known because they worked. I found no data on what share of viral people ever get a deal, or how fast.
- Moo Deng merchandise dates conflict: one outlet says it was unveiled 8 Sep ([Mothership](https://mothership.sg/2024/09/thailand-zoo-baby-hippo/)), another says the first wave came the week of 21 Sep ([The Star](https://www.thestar.com.my/aseanplus/aseanplus-news/2024/09/21/adorable-baby-hippo-moo-deng-to-get-her-own-line-of-products)).
- The boohooMAN deal rests on two entertainment outlets; the "five figures" amount is unconfirmed.
- The Nanyang deal rests on one outlet, read through a search extract because the page was blocked.
- No well-documented 2026 case of an ordinary *person* was found; the 2026 example is an animal.
- Deal values are mostly undisclosed.
