# Decision log: Sprinto Lead Discovery

Every significant choice: what was picked, what was rejected, why, and what we gave up.
**Decided by** shows whose call it was:
- **Satwik**: your call.
- **Satwik (Claude's rec)**: you accepted Claude's recommendation.
- **Claude, unconfirmed**: Claude's default or interpretation, not yet confirmed. Confirm or overturn these before relying on them.

Format: Decision · Options · Chosen · Why · Tradeoffs accepted · Decided by · Date

> 18 Dec: every entry that was "Claude, unconfirmed" in the original log was reviewed during planning. They are all now confirmed (marked "confirmed 18 Dec"), and D6, D10 and D17 were changed as noted.

---

## Scope and architecture

### D1. Build Phase 1 only
- **Options:** whole workflow now · discovery, qualification and contacts now, outreach later
- **Chosen:** Phase 1 only (discover → qualify → find contacts → store → dashboard). No drafting or sending.
- **Why:** the next class session covers outreach drafting.
- **Tradeoffs:** the data model reserves fields for Phase 2 (`outreach_status`) without building it.
- **Decided by:** Satwik · 16 Dec

### D2. A working product, built to be sold
- **Options:** class demo · working pipeline · code skeleton
- **Chosen:** a working pipeline, end to end, as if it will be sold.
- **Why:** the build should be good enough to sell.
- **Tradeoffs:** more engineering (error handling, auth, logging, tests) than a demo needs.
- **Decided by:** Satwik · 16 Dec

### D3. Pipeline on GitHub Actions, dashboard on Vercel
- **Options:** everything on Vercel · pipeline on GitHub Actions and dashboard on Vercel · pipeline on the laptop
- **Chosen:** the pipeline runs on GitHub Actions (laptop fallback: `python -m pipeline`), and the dashboard is on Vercel.
- **Why:** Vercel functions have time limits that a loop scraping 10 companies would hit.
- **Tradeoffs:** two deployments to keep in sync. GitHub's scheduled runs can start late.
- **Decided by:** Satwik (platforms and split, confirmed 18 Dec) · 16 Dec

### D4. Run at 8 AM IST on weekdays
- **Chosen:** cron `30 2 * * 1-5` (UTC).
- **Decided by:** Satwik (IST confirmed 18 Dec) · 16 Dec

---

## Qualification logic

### D5. The Evidence Map is config, not code
- **Options:** rules written in code · rules in a config file
- **Chosen:** `config/evidence_map.yaml`, validated at startup. A bad config fails the run before any credits are spent.
- **Why:** a client can change the questions, pages, limits and rules without a code change.
- **Tradeoffs:** the config format has to be validated, and a bad config can break a run.
- **Decided by:** Satwik (confirmed 18 Dec) · 16 Dec

### D6. Loop limit: 4 extra pages per company; the homepage counts toward a question's limit
> Changed for Q1 by D47 (21 Dec).
- **Options for the homepage:** not counted toward a question's limit · counted
- **Chosen:** at most 4 fetches after the homepage (global cap), plus each question's own limit. **The homepage counts** toward a question's own limit.
- **Effect with the default limits:** Q1 (certified?) and Q2 (B2B SaaS?) are answered from the homepage only (limit 1 each). /security, /trust, /product and /about are only reached if a client raises those limits in config. Q3 (stage) may fetch /careers then /pricing (limit 2).
- **Why:** fewer credits per company.
- **Tradeoffs:** more Q1/Q2 answers stay unanswered, so more companies get flagged for manual review.
- **Decided by:** Satwik (limit of 4: 16 Dec; homepage counts: 18 Dec)

### D7. Gemini extracts facts, code decides the status
- **Options:** ask Gemini "does this company qualify?" · Gemini extracts facts and quotes, and rules in code decide
- **Chosen:** extract, then decide in code. Any fact whose quote isn't actually in the page text is thrown away.
- **Why:** every status can be explained and tested, and made-up facts get caught.
- **Tradeoffs:** a fixed answer format and rule code to maintain; misses facts worded in unusual ways.
- **Decided by:** Satwik (confirmed 18 Dec) · 16 Dec

### D8. Keep dropped and flagged companies, with a mark
- **Chosen:** store every shortlisted company with a status: `qualified`, `flagged`, `dropped`, `waiting_for_credits` or `contact_pending`.
- **Why:** you can see and fix everything the system rejected.
- **Decided by:** Satwik · 16 Dec

---

## Data sources

### D9. Sources, given what we have access to
- **Chosen:** TechCrunch and Google News RSS (plus config-added RSS feeds) for discovery. Dealroom is a disabled adapter slot (no access). G2, Indeed and Wellfound are disabled stub adapters. Greenhouse, Lever and Ashby public job-board APIs are used to count open roles.
- **Research (18 Dec):** G2 has no public API (vendor-account only). Indeed's Publisher API is retired, and its current APIs are for employers and ATS partners only. Wellfound has no public API. None of the three has a legitimate path for us.
- **Why:** use what works legally with the access we have.
- **Tradeoffs:** fewer discovery sources, so Stage 1 may surface fewer companies.
- **Decided by:** Satwik (confirmed 18 Dec) · 16 Dec

### D10. Hunter on the free tier, guarded
- **Chosen:** check the remaining quota every run, never spend on dropped companies, and mark companies `contact_pending` when credits run out.
- **Correction (18 Dec, from Hunter's docs):** the free plan is **50 credits/month**. A Domain Search costs 1 credit when it returns 1–10 emails and 0 when it finds none, and repeat searches in the same period are free. That covers **about 50 qualified-company lookups a month (~2.3 per weekday)**, not ~200. Any surplus becomes `contact_pending`. Hunter Starter (2,000 credits/month) removes the limit.
- **Decided by:** Satwik (free tier) · 16 Dec

### D11. Hunter lookups for flagged companies happen when the flag is cleared
- **Options:** look up right away for flagged companies · look up only once the flag is cleared
- **Chosen:** once the flag is cleared. Flagged companies show "No contact yet", and the user is told up front that outreach can't be sent without a contact.
- **Why:** don't spend scarce credits on companies that may be dropped after review.
- **Tradeoffs:** a short wait for the contact after clearing a flag; if credits are out at that moment, the company shows `contact_pending`.
- **Decided by:** Satwik · 18 Dec

---

## Fetching

### D12. BetterFetch is primary, our scraper runs in shadow mode
- **Options:** our scraper first with BetterFetch as backup · BetterFetch primary · BetterFetch primary with our scraper running alongside
- **Chosen:** BetterFetch drives everything the client sees. Our scraper fetches the same pages alongside it, and its output is only logged for comparison. `SHADOW_FETCHER_ENABLED` switches it off.
- **Why:** reliable results for the client now, plus real data to decide later whether our own scraper is good enough.
- **Tradeoffs:** every page uses a credit. Gemini cost is roughly double. The client's results depend on an outside service.
- **Decided by:** Satwik · 17 Dec

### D13. The shadow follows BetterFetch's path
- **Options:** the shadow fetches the same pages BetterFetch's loop chooses · two independent loops
- **Chosen:** same pages.
- **Why:** a clean page-by-page comparison.
- **Tradeoffs:** we never see the final status our scraper would reach on its own.
- **Decided by:** Satwik (confirmed 18 Dec) · 17 Dec

### D14. When BetterFetch fails on a page: skip it, never fall back to our scraper
- **Chosen:** skip the page and note the reason in the evidence trail.
- **Why:** everything the client sees comes from one source.
- **Tradeoffs:** more companies get flagged when sites block BetterFetch.
- **Decided by:** Satwik · 17 Dec

### D15. When credits run out: stop and queue
- **Chosen:** stop all fetching. Unfinished companies become `waiting_for_credits` (never flagged or dropped). The run is marked "Stopped: out of credits", and the job exits non-zero so GitHub emails the repo owner. Waiting companies go first on the next run.
- **How it's detected (BetterFetch docs, 18 Dec):** HTTP 402 with `errorCode: credits_exhausted`, then confirmed with `GET /api/v1/account` (`creditsBalance`).
- **Why:** never give a company a wrong status because pages weren't fetched.
- **Decided by:** Satwik · 17 Dec

---

## Alerts and operations

### D16. Neutral wording for the client, full detail for the team
- **Chosen:** the client sees "Daily scraping limit reached… our team has been notified." The team sees the balance, vendor names and top-up links.
- **Why:** showing the client vendor names and a "Top up" button reveals your setup and makes it look like the fix is their job.
- **Decided by:** Satwik (Claude's rec) · 17 Dec

### D17. Alerts go to the team only, on Slack and email; email only if free
- **Options for email:** Resend free tier · Gmail SMTP + App Password · Gmail API via OAuth · drop email
- **Chosen:** Slack plus **Gmail SMTP with an App Password**, sent to the team only. Each channel is optional and is skipped when its env vars are missing.
- **Why:** Resend's free tier needs a verified domain we own to send to team addresses, and we don't have one. Gmail SMTP is free (about 500 sends a day) and needs no domain. Gmail OAuth was rejected: more setup, and refresh tokens expire after 7 days while the OAuth app is in "Testing".
- **Tradeoffs:** alerts come from a personal Gmail address. Changing the Google password revokes the App Password.
- **Decided by:** Satwik · 18 Dec

### D18. Build the Run now button, with safeguards
- **Chosen:** internal view only. A server route triggers the GitHub workflow using a token limited to this one repo (Actions: read and write). No two runs can overlap (workflow `concurrency` group). The button is disabled when credits are 0 or a run is in progress. A clear error is shown when the token expires, and a Slack alert is sent.
- **Tradeoffs:** a token stored in Vercel, which expires and has to be renewed.
- **Decided by:** Satwik · 17 Dec

---

## Product and access

### D19. Sprinto can clear flags and change any status, and every change is logged
- **Chosen:** clearing a flag makes the company qualified and triggers the contact lookup. A person can move a company between `qualified`, `flagged` and `dropped`. The system-only states (`waiting_for_credits`, `contact_pending`) can't be set by hand. Every change is logged with who, when, from what to what, and a note. The daily run never overwrites a status a person set.
- **Decided by:** Satwik (scope of "any" confirmed 18 Dec)

### D20. Run history: latest run free, older runs paid
- **Chosen:** the latest run is shown in full. Older runs are locked and blurred, with "Contact us to upgrade". Each client organization has a `plan` field; there's no payment system yet.
- **Placeholders:** the server sends placeholder rows to free-plan clients, never the real data blurred in the browser, because a blur can be removed with developer tools.
- **Decided by:** Satwik (paywall and placeholders confirmed 18 Dec)

### D21. Real accounts with roles, not shared passwords
- **Options:** two shared passwords · real accounts with roles
- **Chosen:** each person signs in with their own email, with a `client` or `team` role, checked on the server.
- **Why:** status changes can be traced to a person, and access can be removed person by person.
- **Decided by:** Satwik · 18 Dec

### D22. Hide empty status filters
- **Chosen:** a filter only appears when at least one company has that status.
- **Decided by:** Satwik · 18 Dec

---

## Decided during planning (18 Dec)

### D23. Stack: Python pipeline + Next.js dashboard
- **Options:** one TypeScript monorepo · Python pipeline + Next.js (TypeScript) dashboard
- **Chosen:** Python 3.12 pipeline; Next.js dashboard.
- **Why:** Python has the strongest scraping, text-cleaning and data-validation libraries (httpx, BeautifulSoup, pydantic, feedparser).
- **Tradeoffs:** two languages. The DB schema belongs to the Python side (SQL migrations) and the dashboard reads it with hand-written typed queries. The Hunter call on flag-clear exists in both (Python and TS) and is covered by the same fixture-based tests.
- **Decided by:** Satwik · 18 Dec

### D24. Database: Supabase (Postgres + Storage)
- **Options:** Neon · Supabase · Neon + Vercel Blob
- **Chosen:** Supabase Postgres, plus Supabase Storage for raw page texts.
- **Free tier (checked 18 Dec):** 500 MB DB, 1 GB file storage, 5 GB egress, 2 active projects, no backups.
- **Tradeoffs:** **free projects pause after 1 week of inactivity**. The weekday runs keep it active, but a long holiday break with no runs could pause it (manual unpause in the Supabase dashboard). The DB is 500 MB, so raw page texts go to Storage (D33).
- **Rejected:** Neon (1 GB, never pauses, but would need a separate place for raw texts) and Neon + Vercel Blob (an extra service).
- **Decided by:** Satwik · 18 Dec

### D25. Auth: Clerk
- **Options:** Clerk · Better Auth (self-hosted) · Neon Auth · Supabase Auth
- **Chosen:** Clerk (email code / magic-link sign-in). Roles and organizations live in our own `users` and `organizations` tables, and every page and API route checks them on the server.
- **Free tier (checked 18 Dec):** Hobby, 50,000 monthly retained users per app, fixed 7-day session. Clerk sends the sign-in emails, so we need no email domain.
- **Rejected:** Better Auth (we'd have to send sign-in emails, which needs a domain we don't have), Supabase Auth (its default email sender is for testing only and needs custom SMTP), Neon Auth (not using Neon).
- **Tradeoffs:** vendor lock-in. User identities live in Clerk and are mirrored to `users` on first sign-in.
- **Decided by:** Satwik · 18 Dec

### D26. Discovery sources and queries
- **Chosen:** TechCrunch venture RSS, Google News RSS search queries (Series A/B/C plus SaaS/B2B terms, last 2 days) and any RSS feeds added in `config/sources.yaml`. All are on by default.
- **Tradeoffs:** Google News RSS is unofficial and its item links are Google redirects (no publisher URL). We use only its title, description and source.
- **Decided by:** Satwik · 18 Dec

### D27. Getting a company's domain from a news item
- **Options:** article outbound links · Gemini + Google Search grounding · name-guess + verify · Hunter company→domain
- **Chosen:** article outbound links first, where the article is fetchable (TechCrunch). Otherwise, Gemini with Google Search grounding. Every candidate domain is then verified by a free plain-HTTP homepage check for the company name; if that fails, the company isn't shortlisted and the reason is logged.
- **Rejected:** name-guessing (wrong for common names) and Hunter (spends scarce credits).
- **Tradeoffs:** grounded Gemini calls may be billed per request beyond the free allowance. A same-name company can slip through when the homepage check is loose.
- **Decided by:** Satwik · 18 Dec

### D28. Fetcher comparison page: team role plus its own password
- **Options:** team role only · team role + separate password
- **Chosen:** both. Only team-role users can reach it, and they also enter `COMPARISON_PASSWORD` (a signed httpOnly cookie, 12 h).
- **Decided by:** Satwik · 18 Dec

### D29. Tenancy: a single client for now
- **Options:** single client (Sprinto) · multi-client now
- **Chosen:** one config and one company list. Tables carry `org_id` so multi-client can be added later.
- **Decided by:** Satwik · 18 Dec

### D30. Funding stage not stated in the news item
- **Options:** keep it · keep it if the amount fits a range · drop it
- **Chosen:** keep it, and let Evidence Map Q3 (Right stage?) decide. Items that clearly state seed, pre-seed or Series D+ are filtered out at Stage 1.
- **Tradeoffs:** more candidates, so more credits spent per run.
- **Decided by:** Satwik · 18 Dec

### D31. Re-discovery window
- **Options:** never re-shortlist a domain · re-eligible after N days on a new funding event
- **Chosen:** re-eligible after `rediscover_after_days` (default 180), and only on a new funding event (a different round, or a newer article). Old evidence and status history are kept. A status a person set is never overwritten.
- **Decided by:** Satwik · 18 Dec

### D32. How people get accounts: domain allowlist
- **Options:** invite-only · domain allowlist
- **Chosen:** an `allowed_domains` table (email domain → organization + role). On first sign-in, a user whose email domain is listed is created with that role. Anyone else sees "No access".
- **Tradeoffs:** anyone with a mailbox on an allowed domain gets in, so the list has to be kept tight.
- **Decided by:** Satwik · 18 Dec

### D33. Raw page texts in Supabase Storage
- **Options:** Supabase Storage (gzip, pointer in the DB) · gzipped column in Postgres
- **Chosen:** Storage bucket `raw-pages`, gzipped, pruned after `raw_retention_days` (default 90).
- **Why:** about 3 MB/day of raw text would fill the 500 MB free DB in about 5 months.
- **Decided by:** Satwik · 18 Dec

### D34. No contact matches the POC hierarchy
- **Options:** mark `no_contact_found` · fall back to the most senior executive Hunter returned
- **Chosen:** fall back, with the contact labelled `fallback` (versus `hierarchy`) on the dashboard.
- **Decided by:** Satwik · 18 Dec

### D35. Gemini model
- **Options:** latest Flash · latest Pro
- **Chosen:** the newest generally available Flash model on the key, set via the `GEMINI_MODEL` env var (never hardcoded).
- **Decided by:** Satwik · 18 Dec

### D36. Dashboard visual design
- **Options:** shadcn/ui neutral · shadcn/ui + Sprinto brand · Tremor · match a mockup
- **Chosen:** shadcn/ui-style components themed with Sprinto's brand colours.
- **Decided by:** Satwik · 18 Dec

### D37. Phase 2: flagged company with no contact
> Settled 21 Dec: see the Phase 2 defaults.
- **Chosen:** deferred to Phase 2 (block drafting and sending, or allow drafting and block sending). Phase 1 only shows that outreach can't be sent until the flag is cleared.
- **Decided by:** Satwik · 18 Dec

---

## Defaults Claude chose during planning (Satwik approved the plan that listed them, 18 Dec)
- `waiting_for_credits` companies are processed first, oldest first, and count toward the shortlist size.
- After those, candidates are ordered by stage stated (A–C) first, then by article date (newest first).
- Hunter Domain Search uses `seniority=executive,senior`, `department=executive,it,legal,management`, `limit=10`. The POC is picked from the results by matching titles against regexes in `config/icp.yaml`.
- Users can't set system-only statuses (`waiting_for_credits`, `contact_pending`) by hand.

---

### D38. "No certification found" counts as an answer (Q1)
- **Problem:** Q1 is "sufficient when a named certification is present". A non-certified company never shows one, so under the literal rule every non-certified company (Sprinto's target) would be flagged.
- **Options:** absence on a fetched page = "No" · keep literal (always flag)
- **Chosen:** if the page Q1 looks at was fetched successfully, its footer was captured, and it names no certification, then Q1 is answered "not certified". The evidence reads "No certification named on the page (footer checked)". Q1 is only unanswered (→ qualified with a flag) when the page couldn't be fetched or no footer came back. Config: `absence_is_answer` in `evidence_map.yaml`.
- **Tradeoffs:** a certification shown only as an image badge, with no text, is missed.
- **Decided by:** Satwik · 18 Dec

### D39. The middle tier ("qualified, flagged") is qualified and gets a Hunter lookup
- **Options:** status qualified + flag note, with Hunter · status flagged, no Hunter until cleared
- **Chosen:** status `qualified`, rank 2, with the flag notes shown (e.g. "stage not confirmed"). It gets a Hunter lookup in the run. Only `manual_review` outcomes become `flagged` (rank 3).
- **Tradeoffs:** spends more of the 50 Hunter credits/month.
- **Decided by:** Satwik · 18 Dec

---

## Phase 2: research and drafting (21 Dec)

Spec: `docs/phase2-prompt.md`. All of D40–D49 were decided by **Satwik · 21 Dec**.

### D40. When research runs
| Option | Pros | Cons |
|---|---|---|
| **On click (chosen)** | nothing spent on companies nobody drafts for; freshest facts | the first draft takes a few minutes |
| End of each daily run | ready when someone clicks | spends calls on every qualified company |

Results are reused for 7 days, so "Try again" doesn't repeat the searches.

### D41. Where the job runs
| Option | Pros | Cons |
|---|---|---|
| **GitHub Actions, `draft.yml` (chosen)** | free; same setup as the daily run; no time limit problem | runner start-up time; logs are public because the repo is |
| Vercel function | faster start | the tool is a Python program with a 30–90 s run; request limits |

Because the logs are public, the workflow gets only a job id and logs only ids, counts and timings.

### D42. What stops drafting
- **Chosen:** `CONFIRM` or `TODO` in any pitch field blocks drafting, except proof points. An unconfirmed proof point is skipped. To use one, its `status` must start with "confirmed" or "approved".
- **Rejected:** proof points block too (nothing could be drafted until all three are confirmed).

### D43. Raw tool output
- **Chosen:** keep all of it for 30 days, person searches included, in the private Storage bucket `research-raw`. Never linked or shown in the dashboard.
- **Rejected:** keep company searches only; keep nothing.
- **Tradeoff:** raw files can contain sensitive personal posts. This is the one exception to "never store sensitive text". The facts table, trace, prompts and logs never hold it, and the database refuses a sensitive fact that has text.

### D44. Facts per email
- **Chosen:** up to 2 company facts, plus at most 1 from the contact's own public work. With a personal opener, 1 company fact.
- **Rejected:** 1 (thin), 3 or more (reads like a dossier).

### D45. Second test company
- **Chosen:** take it from a pipeline run. That day's scheduled run had already qualified more companies, so no extra run was made. Tests used Kira and Hercules (sources), then Kira and Tera AI (drafts).

### D46. Research sources
| Source | Tested on 2 companies, laptop and GitHub | Decision |
|---|---|---|
| Job boards | useful: job posts mention SOC 2 and security reviews | **on** (company) |
| Google News RSS (our own code) | relevant recent stories for both | **on** |
| Hacker News | mostly nothing; free and fast | **on** |
| YouTube | wrong companies for company search; some hits for contacts | **on, contacts only** |
| Brave web search | not tested (needs a key) | **on once `BRAVE_API_KEY` is set** |
| Keyless web search, Reddit | blocked in both places | off |
| GitHub | nearly all unrelated | off |

Brave gives $5 of free credit a month (about 1,000 searches) and needs a card on file. We stop at 900 (`research.brave_monthly_limit`). Without a key it is skipped. LinkedIn and X need paid keys, so personal openers will be rare.

### D47. Phase 1 also checks security and trust pages (changes D6 for Q1)
- **Problem:** the homepage alone missed certifications. Crux's `/security` page states SOC 2 Type 2, yet it qualified.
- **Chosen:** Q1's fetch limit is 3 (homepage, /security, /trust), up to 2 more page credits per company.
- **Also:** a trust center that names no readable certification (Hercules) now gives "can't tell", so the company qualifies with a flag instead of counting as "not certified". `max_failed_fetches_per_company` went from 4 to 6, because most sites have neither page.
- **Not done:** companies already in the database were not reassessed.

### D48. Angle for AI companies
- **Options:** AI governance ranks above fresh funding · fresh funding first
- **Chosen:** keep AI governance above fresh funding (signal priority 5 over 6), as in the pitch file. Stronger signals (priorities 1–4) still win.
- **Tradeoff:** many AI startups get the same angle, and the Series A question still asks about SOC 2.

### D49. The closing question for AI companies
- **Options:** keep the stage's question · a question matching the AI angle
- **Chosen:** when the AI product signal wins, at any stage, the email closes with "Are buyers asking how you handle AI yet?" instead of the stage's question.
- **Why:** the first live draft (21 Dec) pitched AI governance, then asked about SOC 2.
- **How:** an optional `ask` on a signal in `config/sprinto_pitch.yaml`.

### Phase 2 defaults (in the plan Satwik approved)
1. All 5 value points are kept (the spec says 4). Each email uses one.
2. The "Compliance / Security lead" tier is split by job title. A fallback contact with no matching level gets no role framing.
3. The stage's ask (or the signal's own, D49) and the opt-out line are inserted word for word by code. Gemini never writes them.
4. One saved draft per contact. "Try again" appears only after a failure.
5. At most 20 drafts a day (`drafting.max_drafts_per_day`).
6. Pages that refuse bots (401, 403, 405, 429, 999) count as working links; 404, 410 and dead domains don't.
7. **Settles D37:** a flagged company can be drafted for only once it is cleared and has a contact.

### Phase 2 build choices (Claude, unconfirmed: review these)
- **B14. last30days is vendored** in `pipeline/vendor/last30days` at commit `827d1080b3dfde26158dc8705176d3dfbef8061c` (v5.1.0, MIT), unmodified. It runs in a subprocess with an empty home folder and none of our keys, and its own AI reranking is off.
- **B15. A second Gemini call checks the wording.** Code checks sources, numbers, names and length, but can't tell whether a sentence claims more than its source. Any unsupported line fails the draft. This doubles the calls per attempt.
- **B16. Only one fact about the contact ever reaches a prompt,** and the opener must use it, so nothing unused about a person is kept with a draft.
- **B17. `requireTeam()` returns a real 403** for every internal page (it used to redirect). This uses Next's experimental `authInterrupts`.
- **B19. A web search result counts only if the company is in the page's title or the page is on its own site.** The first live draft had kept two articles that only named the company in a sidebar.
- **B18. Facts from Google News link to Google's redirect,** not the publisher's address.

---

## Build-time decisions (Claude, unconfirmed: review these)

### B1. Schema as plain SQL migrations; psycopg instead of SQLAlchemy/Alembic
- **Chosen:** `pipeline/src/pipeline/db/migrations/*.sql`, applied by `python -m pipeline migrate` (also run automatically at the start of every run). All SQL lives in `db/store.py`. The dashboard queries the same tables with postgres.js.
- **Rejected:** SQLAlchemy + Alembic (the plan said this). It adds an ORM layer for ~15 tables, and the TypeScript side couldn't reuse its models anyway.
- **Tradeoffs:** no auto-generated migrations; schema changes are hand-written SQL.

### B2. "Contact pending" is shown, not stored as a company status
- **Chosen:** `companies.status` holds qualified / flagged / dropped / waiting_for_credits / queued. Contact state is a separate `contact_status` (none / pending / found / not_found). The dashboard shows "Contact pending" for qualified + pending, with its own chip and filter.
- **Why:** a person-set status is never overwritten by a run (D19). Storing `contact_pending` as the status would let the Hunter retry overwrite "qualified" set by a person.

### B3. New internal status `queued`
- **Chosen:** shortlisted companies are stored as `queued` before assessment. If an assessment crashes (e.g. Gemini down), the company stays `queued` and is retried first on the next run. After 3 failed attempts it becomes `flagged` with the reason "Couldn't assess automatically".
- **Why:** a crash or an AI outage must not mark companies flagged or dropped. This is the same principle as D15 for credits.

### B4. Next.js Cache Components turned off
- **Chosen:** `cacheComponents: false` in `dashboard/next.config.ts`; every page renders per request.
- **Why:** every page is per-user, authenticated, and reads live data, so there is nothing to prerender. The previous caching model is still supported in Next 16 (not deprecated).

### B5. Failed page fetches don't use up a question's fetch limit
- **Chosen:** only successful fetches count toward `fetch_limit` and `extra_page_cap`. Failed fetches cost no BetterFetch credits and have their own cap, `max_failed_fetches_per_company` (default 4). So a 404 on a guessed `/careers` path lets the loop try the next page in the list.
- **Tradeoffs:** a site with many broken links costs a few extra (free) requests.

### B6. Q3 can be answered from the news article (`seed_from_discovery: true`)
- **Chosen:** if the funding article states Series A/B/C, and the quote is verified against the article text, that counts as "funding stage named". Q3 then needs no page fetch, which saves credits. The evidence trail shows the quote marked "from news article".
- **Turn off:** `seed_from_discovery: false` in the Evidence Map to always check the careers page.

### B7. Job-board APIs don't use page credits or the fetch limit
- **Chosen:** when a careers link points at Greenhouse, Lever or Ashby, the open-role count comes from their public API. It is recorded as evidence with provenance "job board API". It doesn't count toward Q3's fetch limit or the global cap.

### B8. BetterFetch is asked for HTML too, to find the footer
- **Chosen:** `formats: ["markdown", "links", "html"]`. The footer is read from the HTML's `<footer>` (or `role=contentinfo`, or a `*footer*` class/id). If none exists, the last part of the markdown is used, but only when it contains a copyright line. Same 1 credit per page.

### B9. One run row per execution; idempotency per company per day
- **Chosen:** each execution (scheduled, manual or local) gets its own `runs` row for history. Duplicates are prevented by `run_companies` (unique company + IST date), by skipping companies already processed today, and by unique keys on companies (domain), funding events (article URL) and contacts (company + email).

### B10. Database tests use an embedded Postgres (`pgserver`)
- **Why:** the store and runner are tested against real SQL without Docker or a cloud database.

### B11. Brand colours approximate Sprinto's mulberry palette
- **Why:** sprinto.com blocked fetching its CSS. The colours are CSS variables in `dashboard/src/app/globals.css`; replace them with the exact brand-kit values.

### B13. Access rules can name one exact address, which overrides its domain
- **Why:** Satwik needs team access while the rest of mastersunion.org is client (18 Dec). Domain-only rules couldn't express that.
- **Chosen:** an `allowed_domains` entry is either a domain (`sprinto.com`) or one address (`name@company.com`). At sign-in the exact address wins over its domain. Changing a rule also updates people who already signed in; a domain change never overrides a person with their own address rule. Same command: `python -m pipeline allow-domain <domain or address> <client|team>`.

### B12. Other small choices
- Run date uses the IST calendar date (D4).
- D35 applied: `GEMINI_MODEL=gemini-3.8-flash`, the newest Flash model on the key as of 18 Dec (`gemini-flash-latest` is not served by the API).
- Free-plan clients see at most 8 blurred placeholder rows. Only the count of older runs is sent, never their data.
- GitHub's dispatch API doesn't return a run ID, so "Run now" links to the workflow's runs page. Once the run starts, the run row's own GitHub link replaces it.
- Google News items are never fetched (their links are Google redirects). Their domain comes from search grounding.
- Node 26 was installed with Homebrew on the build machine; CI uses Node 24 LTS.
- Supabase from GitHub Actions must use the pooler URL (IPv4), because the direct database host is IPv6-only.
