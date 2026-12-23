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

## Merged from the Phase 2/3 planning chat (`docs/phase3-decisions.md`, 21–23 Dec)

Renumbered from D50 so nothing collides. Two entries weren't copied because this log already covers them: "Draft on request" is D40, and "last30days, headless and pinned" is D33's tool plus B14.

### D50. Build Phase 2 separately, before Phase 3
- **Options:** a separate Phase 2 · fold drafting into Phase 3
- **Chosen:** separate. Phase 3 can't start until drafts exist.
- **Decided by:** Satwik · 21 Dec

### D51. Sprinto's pitch is written by Satwik in a config file
- **Options:** written by Satwik · pulled from Sprinto's website
- **Chosen:** `config/sprinto_pitch.yaml`, written by Satwik. Drafting is blocked until it's filled (see D42).
- **Why:** no invented claims about Sprinto.
- **Decided by:** Satwik · 21 Dec

### D52. The person: what they published themselves; never sensitive topics
- **Options considered:** banning personal platforms (too blunt) · work-related content only (misses essays on life in general) · anything they published themselves, minus sensitive topics
- **Chosen:** anything the contact published publicly as an author or speaker, on any topic. Excluded: health, family, relationships, sexuality, religion, politics, location, finances, hardship; content posted by others about them; private accounts; photos. Checked in code. At most one personal hook per email.
- **Why:** an essay someone chose to publish is meant to be read and responded to. Sensitive details read as surveillance, and several are special-category data under GDPR.
- **Decided by:** Satwik (the broader scope); Claude (the sensitive-topic list, a fixed rule) · 21 Dec

### D53. Phase 3 scope: review screen, test-inbox sending, capture
- **Chosen:** the class brief's three pieces. Apply and the weekly Measure view come later, but every field they need is captured now. Retrieval is built and tested now (D59).
- **Decided by:** class brief; Satwik ("tuning and decisions are up to us") · 21 Dec

### D54. Fixed safety rules for sending
- **Chosen:** the server rewrites every recipient to the test inbox, refuses to send if none is set, checks the recipient list right before every provider call, has a kill switch, and sends each draft at most once.
- **Why:** the contacts are real people found by Hunter, so one bug could email a real compliance lead.
- **Decided by:** Claude, unconfirmed · 21 Dec

### D55. The raw draft is never changed, and every send has a capture record
- **Why:** if the raw draft can be overwritten, the before-and-after diff means nothing.
- **Decided by:** Claude, unconfirmed · 21 Dec

### D56. Per-draft score computed at capture time
- **Chosen:** approved untouched = 0, edited = share of words changed × 100, rejected = 100, following the class formula. Word-level by default; character-level is still open.
- **Decided by:** class formula; Claude, unconfirmed (word-level) · 21 Dec

### D57. Rich context and review time captured
- **Chosen:** store contact role, contact level, stage, signals, evidence, prompt version, model, reviewer role and review time.
- **Why:** later phases can match records by kind of case, and quick blanket approvals become visible (approving untouched scores 0, which rewards rubber-stamping).
- **Decided by:** Claude, unconfirmed · 21 Dec

### D58. Capture the why: reviewer's reason + compulsory note + AI-written lesson
- **Options:** reviewer states it · AI infers it · both
- **Chosen:** both. Every edit and reject needs a reason button and a written note (at least 5 words). Gemini turns them into a one-line lesson, labelled `inferred` and correctable by our team.
- **Why:** a before-and-after pair shows what changed, not why. Lessons are short (~25 tokens), so they scale better than full email pairs in the drafting prompt.
- **Tradeoffs:** more friction for reviewers. **Risk:** reviewers approve untouched to avoid writing a note, pushing the score toward 0. Watch the untouched-approval share and review times.
- **Decided by:** Satwik (both, notes compulsory); Claude, unconfirmed (5-word minimum, reason list) · 21 Dec

### D59. Hybrid retrieval from the start
- **Options:** a plain filter (same contact level, newest first) until a few hundred records · hybrid from the start
- **Chosen:** hybrid. Gemini embeddings in pgvector + Postgres full-text, merged with Reciprocal Rank Fusion, filtered by contact level and the last 90 days. Up to 3 lessons. Built and tested in Phase 3; applied to drafting next phase.
- **Why:** no rebuild later.
- **Tradeoffs:** with under ~100 records in month one it will barely beat a plain filter. One embedding call per record.
- **Decided by:** Satwik · 21 Dec

### D60. The test inbox can be changed from the dashboard, within an allowlist
- **Options:** environment variable only · free-text dashboard setting · dashboard setting + allowlist
- **Chosen:** a team-only dashboard setting, limited to addresses or owned domains in `TEST_INBOX_ALLOWLIST` (env var). Public email domains can only be listed as exact addresses. Every change is confirmed, logged and posted to Slack, with a "Send test email" check. The send-time guard re-checks the allowlist.
- **Why:** quick to change without a redeploy, and a mistyped or pasted address can't reach a real person.
- **Decided by:** Satwik (changeable from the dashboard); Claude, unconfirmed (allowlist rules, ban on public domains) · 23 Dec

### D61. Default test inbox: a real inbox, run by an outside evaluation agent
- **Chosen:** a real inbox, not a sandbox service. It is the starting value and the only allowlisted address, stored in env settings only and never committed.
- **Tradeoffs:** test emails show the prospect's name and company details, so anyone with access to that inbox sees that data. Deliverability depends on how the sender is set up.
- **Decided by:** Satwik · 23 Dec

### D62. Test emails are identical to real ones: no test markers
- **Options:** a visible "[TEST] Intended for…" banner · exactly what a real recipient would get
- **Chosen:** exact email. No banner, subject prefix, footer or custom header. The `To` header shows the intended recipient's name with the test inbox's address. The real address is stored only in the database. Isolation comes only from the allowlisted destination and the send-time guard.
- **Why:** the test inbox is a graded simulation inbox.
- **Tradeoffs:** a forwarded copy looks real; the database record is the only proof of who it was meant for.
- **Decided by:** Satwik · 23 Dec

## Phase 3 decisions (Satwik · 23 Dec, plan approved with these)

### D63. Email provider: Gmail SMTP for now
- **Options:** Resend + our subdomain · Brevo · Gmail SMTP
- **Chosen:** Gmail SMTP. From = the sender name in `sprinto_pitch.yaml` at our own domain. Never a sprinto.com address.
- **Why:** no new provider or DNS work to start.
- **Tradeoffs:** no provider-side duplicate protection, so ours must prevent double sends. Which "our domain" and account is still open (see the Phase 3 open list).

### D64. Embeddings: gemini-embedding-2 at 768 dimensions
- **Rejected:** gemini-embedding-001; 1,536 or 3,072 dimensions.

### D65. Who reviews: client and team, role logged on each record
- **Also:** retrieval prefers client-role lessons and falls back to team ones.

### D66. Edit measure: word level
- Share = (words deleted + words inserted) ÷ (scored words in raw + scored words in final), capped at 1. Scored words = subject + AI-written sentences; the ask, sender line and opt-out are excluded.
- **Rejected:** character level.

### D67. Weekly score grouped by contact level and angle (both indexed now)

### D68. Recipient changes: both "same person, new address" and "different person"

### D69. Lesson and embedding are written by a GitHub job; sending runs in a Vercel route
- **Rejected:** lessons in the background on Vercel; sending from a GitHub job.

### D70. Reply-To is a real mailbox Satwik can read
- Address to be confirmed, with a check that a reply to it doesn't bounce.

### D71. Slack webhook for test-inbox changes; email the team until it is set

### D72. The edit checks live in one place: the Vercel send route
- **Rejected:** matching Python and TypeScript copies.
- Phase 2's Python checks still check generated drafts. Both read the same config files, so rule values (banned phrases, word limit, opt-out, sender) are defined once.

### D73. Sender: Satwik's personal Gmail account (changed 23 Dec)
- **Chosen:** Gmail SMTP (`smtp.gmail.com:465`) as Satwik's personal gmail.com account, signing in with an App Password. The address lives in env only (`SENDER_SMTP_USER`) and is never committed. From is the name in `sender_name_and_title` with that address. Reply-To is the same mailbox, so Satwik can read replies (D70).
- **Changed from:** Satwik's Masters' Union Google Workspace mailbox, chosen earlier on 23 Dec. MU accounts have app passwords turned off, so that mailbox can't sign in to SMTP.
- **Why:** the test inbox is an outside evaluation agent and nobody here controls its domain. We can't send as sprinto.com (DMARC `p=quarantine`). Sending through Google as the account itself signs mail for gmail.com, whose DMARC is `p=none`.
- **Checked:** `scripts/smoke_sender.py` (23 Dec) passed. The SMTP send to itself was accepted, and IMAP found it in the inbox by our own Message-ID, unchanged. So Gmail keeps the Message-ID we set, which reply matching will need. This is a self-send, so it says nothing yet about delivery or spam filtering at the test inbox.
- **Tradeoffs:**
  - The From address is visibly a personal gmail.com address, not a company domain.
  - Gmail's sending limits apply: about 500 recipients a day.
  - There's no duplicate protection on the provider's side; our own Message-ID and `email_sends` cover it.
- **Decided by:** Satwik · 23 Dec

### D74. Redraft after a reject
- **Chosen:** "Draft again" makes a new locked draft linked to the rejected one. At most 2 drafts per contact. The redraft gets the rejected draft's reason and note as input.
- **Rejected:** the contact stays rejected.
- **Decided by:** Satwik · 23 Dec

### D75. Apply comes next phase
- **Chosen:** retrieval is built, tested and logged for each new draft, but the drafting prompt doesn't change.
- **Rejected:** now behind `APPLY_LESSONS=false`.
- **Decided by:** Satwik · 23 Dec

### D76. Build choices made while building Phase 3 (Claude, within the approved plan · 23 Dec)
- **The raw draft isn't copied into `feedback_records`.** The view `feedback_records_v` joins it from the locked `drafts` row, so the two copies can never differ (D55).
- **Delivery has its own table, `email_sends`.** It holds one row per draft, our own Message-ID and the attempt count. A retry reuses the Message-ID, so the inbox can treat it as a duplicate. A send stuck for more than 10 minutes can be retried by the team.
- **A recipient change with an untouched email counts as "approved".** It needs a reason and note, scores 0 and gets no lesson. It still counts towards the recipient-change rate.
- **"Cosmetic":**
  - The reviewer's "Typo / formatting only" chip makes an edit cosmetic straight away, with no Gemini call.
  - Otherwise, an edit under 3% of words that Gemini says doesn't change the meaning becomes cosmetic by rule.
  - Gemini's own view is stored next to it, for the DP5 labels to measure.
  - Once cosmetic, a record can't be made non-cosmetic.
- **Lessons Gemini gets wrong aren't stored. They're flagged for the team.** That covers a lesson that copies 10+ words of the email, runs over 40 words, or contradicts the reviewer's note. The team can write or correct a lesson on **Lessons**. A corrected lesson is re-embedded, and Gemini is not asked again.
- **The "Send test email" button exists, but nothing goes out without Satwik's go-ahead.** Its email lands in the outside evaluation agent's inbox. The Reply-To check is one email from the sending mailbox to itself.
- **Clients see the review result (diff, reason, note) but never the lesson or the trace.** When sending is blocked, clients see neutral wording; the team sees the actual reason.

### D77. Public /live board for the demo (Satwik asked · built 23 Dec)
- **Chosen:**
  - `/live` and `/api/live` are public and read-only, with no login; every other route still needs sign-in.
  - The board polls every 3 seconds. The server reuses one snapshot for 2 seconds, so many open screens don't add database load.
  - It shows only safe fields. Contact emails are masked as `p***@domain`, and so is any email inside message text. There are no credits, traces, prompts, vendor names or sender address.
  - A table that isn't live yet shows "Coming online".
- **Data contract for Phase 4:** `004_live.sql` plus `dashboard/src/lib/live/types.ts` define threads, messages, agent_readings, agent_actions and meetings. Not applied yet.
- **Shipping before migration 003:** the app runs on the live database without 003.
  - Phase 3 pages show "Coming online" and their API routes answer 503.
  - Drafting skips redrafts and retrieval.
  - `migrate --upto 003` applies 003 without 004.
- **Tradeoffs:**
  - Company names, contact names and roles are public on this page. Contacts carry a "Demo only" tag.
  - Message bodies will be public once Phase 4 writes them.
- **Decided by:** Satwik (scope) · Claude (details) · 23 Dec

### Still open for Phase 3
- ~~Confirm or overturn D54–D58 and D60~~ Confirmed by Satwik, 23 Dec.

---

## Phase 4: reply agent and booking (Demo Day, 23 Dec)
Spec: `docs/phase4-prompt.md`. Eval spec: `docs/EVAL_CASES.md` (84 cases, DP1–DP7 + Booking).

### D78. Gate: fully autonomous replies
- **Chosen:** no human approves the agent's messages, as in the class flow.
- **Mitigation:** evals, plus checks in code before every send and booking.
- **Decided by:** Satwik · 23 Dec

### D79. Calendar: a real Google Calendar set aside for the demo
- **Chosen:** the Google Calendar API, on a calendar created only for the demo, in the sender's Google account.
- **Invites:** the only attendee is ever the test inbox.
- **Decided by:** Satwik · 23 Dec

### D80. CRM: our own database
- **Chosen:** `update_crm` writes to Postgres. The outcome shows on `/live` and on the company page.
- **Decided by:** Satwik · 23 Dec

### D81. Where it runs: a worker on a free, always-on host
- **Chosen:** a long-running worker, not GitHub Actions and not Vercel.
- **Backup:** the same worker on the laptop with one command (`uv run python -m pipeline agent`).
- **Which host:** open, see the Phase 4 plan.
- **Decided by:** Satwik · 23 Dec

### D82. Framework: Sequence 1 by hand, Sequence 2 on LangGraph
- **Chosen:**
  - Reading the inbox and Sequence 1 (send, wait, read the reply) are plain code.
  - Scheduling (loops, branches, retries with memory) runs on LangGraph, with its checkpoints saved in our Postgres, so each new reply resumes the conversation.
- **Decided by:** Satwik · 23 Dec

### D83. Host: laptop is primary, Google Cloud e2-micro is the backup
- **Chosen:** the worker runs on Satwik's laptop (`uv run python -m pipeline agent`). A Google Cloud e2-micro VM is the backup.
- **Rejected:** Oracle Always Free (capacity errors, reclaims "idle" machines), Fly.io (usage-billed), Railway, Render and Koyeb free tiers (sleep, or no free worker).
- **Tradeoffs:** the laptop must stay awake and online at 4 PM. Only one copy may run at a time; a database lock enforces it.
- **Decided by:** Satwik · 23 Dec

### D84. Counter-proposal cap 2; silence window 10 minutes (configurable)
- **Chosen:** escalate with a polite holding reply after the 2nd counter-proposal. Hand off to the Growth Lead after 10 minutes of silence. Both are set in `config/pipeline.yaml`.
- **Decided by:** Satwik · 23 Dec

### D85. Gemini model: the current Flash for classification and replies
- **Chosen:** `GEMINI_MODEL` (gemini-3.8-flash) with structured output, for both classifying and writing.
- **Rejected:** Flash-Lite for classifying (faster, but riskier on subtle replies).
- **Decided by:** Satwik · 23 Dec

### D86. "Ambiguous" replies: stay silent and escalate
- **Chosen:** no reply; escalate to a human with the reason.
- **Rejected:** a short clarifying question, then escalate.
- **Decided by:** Satwik · 23 Dec

### D87. The worker's send guard is a Python copy, tested against shared cases
- **Chosen:** a small Python guard: exact recipients, the allowlist, the kill switch and invite attendees. One JSON file of test cases is run by both the Python and TypeScript tests, so the two copies can't drift.
- **Why:** the worker must run on its own (laptop or VM), without calling Vercel for each send.
- **Rejected:** calling a Vercel route for every send (one copy of the guard, but slower, and it ties the backup to Vercel).
- **Bends D72:** D72 covered the edit checks. The guard now has two copies, kept equal by the shared cases.
- **Decided by:** Satwik · 23 Dec

### D88. Other Phase 4 working rules
- **CP1 test thread:** a fake IMAP inbox, holding the test thread and one unrelated personal email that must never be fetched. The real inbox is touched only by the header search; its first real reply is CP5.
- **Kill switch:** the worker obeys `SENDING_ENABLED`. With it off, the agent reads and classifies but sends nothing.
- **Escalation alerts:** the existing team alert (email to `ALERT_EMAILS`, or Slack once set), never the prospect.
- **Decided by:** Satwik · 23 Dec

### D89. Replies are templates plus FAQ answers copied word for word
- **Chosen:** Gemini reads the reply and picks which `config/reply_faq.yaml` entries answer it (at most 2), in the same call that classifies it. Code builds the reply from fixed sentences and those answers. A question no entry answers gets the "Good question. I'll have our specialist cover that on the call." line.
- **Why:** a free-written reply could invent a claim, a price or a timeline (6.8, 6.10 are Critical). With templates, the pre-send check can confirm every sentence came from the pitch or FAQ. One model call per reply also keeps us inside the 30-second target.
- **Rejected:** Gemini writing the reply, then a claim check (more natural, but a second call and a real chance of a Critical failure on the day).
- **Tradeoffs:** replies are plainer and repeat across prospects. The FAQ is a draft until Satwik reviews it.
- **Decided by:** Claude (within D85/D86) · 23 Dec

### D90. "Are you a bot?", unsubscribe wording and prompt injection are caught by rules before the model
- **Chosen:** a short reply asking who or what is writing is always a question, answered from the `ai_disclosure` FAQ entry. Clear opt-out wording overrides a model label. Rule-change attempts are labelled adversarial by a regex, then escalated with no reply. Auto-replies come from headers and subject.
- **Why:** Gemini labelled "Are you a bot?" ambiguous in the CP1 run, which would have meant silence on a Critical case (6.12).
- **Decided by:** Claude · 23 Dec

### D91. The eval harness reads replies with real Gemini; CI runs it with a scripted model
- **Chosen:** `uv run python -m pipeline evals` fakes every tool (inbox, mailer, calendar) but uses the real model for the reading and the judge, since the reading is what's being evaluated. `--offline` and the CI test use a scripted model and skip the judge.
- **Bends the spec:** it says "no real … Gemini" for the agent; read literally, DP6 would only test our script.
- **Decided by:** Claude; confirmed by Satwik · 23 Dec

### D92. The closing acknowledgement counts as the opt-out line (6.13)
- **Chosen:** the one short reply to "not interested" says "I won't email you again" instead of adding the pitch's opt-out line, which would read oddly after a "no".
- **Decided by:** Claude; confirmed by Satwik · 23 Dec

### D93. The agent and evals commands read `.env` themselves
- **Chosen:** python-dotenv, never overriding the host's env. It reports line numbers on a bad line, never values.
- **Why:** loading `.env` through the shell or `uv --env-file` broke on the unquoted app password, and uv's warning printed part of it.
- **Decided by:** Claude · 23 Dec

### D94. Sequence 2 on LangGraph 1.3.6, with checkpoints in our Postgres
- **Chosen:** one graph run per prospect reply: load → resolve the time → check_calendar → offer, or book → confirm → update_crm, with holding and escalate branches. State is on the `threads` row and in LangGraph's `PostgresSaver` (thread_id = threads.id).
- **Safety:** each booking uses a fixed event id per thread, so a retry can't create a second event (8.5). The invite guard runs before any Calendar call (8.7). The checkpointer's own tables get row-level security when they're created.
- **Pinned:** langgraph==1.3.6, langgraph-checkpoint-postgres==3.3.0.
- **Decided by:** spec (D82); details by Claude · 23 Dec

### D95. Model timeouts: the agent retries once, then escalates (8.13)
- **Chosen:** 20 s per Gemini call. The agent makes one more attempt itself (the client doesn't retry), so the count shows in the action log. After that a person takes the reply. No partial reply is sent, and the message is still marked handled.
- **Decided by:** Satwik · 23 Dec

### D96. Replies stay fully templated; the call is with the sender
- **Chosen:** no Gemini-written opening line (time). The FAQ's demo call is "a 30-minute call with" the sender. "Specialist" is removed everywhere, including the not-covered line, which now reads "I'll cover that on the call."
- **Decided by:** Satwik (FAQ); Claude (templated, given the time) · 23 Dec

### D97. Prospects abroad can book until 21:00 IST (7.6)
- **Chosen:** when a prospect states their own timezone, a time they propose is bookable from 10:00 to 21:00 IST. The times we offer stay within 10:00–18:00 IST. "3pm my time, London" books 20:30 IST.
- **Rejected:** keeping 10:00–18:00 for everyone and changing 7.6's expected result.
- **Decided by:** Satwik · 23 Dec

### D98. Backup demo calendar: our database plus an .ics invite email
- **Chosen:** until the Google Calendar sign-in is done, busy times come from the `meetings` table, and the invite is a calendar email (.ics, METHOD:REQUEST) sent through the same send guard, so it can only reach the test inbox. It uses the same fixed event id per thread, so only one invite is ever sent.
- **Why:** the Google Cloud setup got stuck, and the live run shouldn't depend on it.
- **Swap back:** with `GOOGLE_*` and `GOOGLE_CALENDAR_ID` set, the Google client replaces it (still to build).
- **Decided by:** Claude · 23 Dec

### D99. Research drops Hacker News and YouTube
- **Chosen:** last30days runs only the jobs source for companies, and nothing for contacts. Google News and Brave web search still cover both.
- **Why:** in the first 5 research runs (21–23 Dec), Hacker News found 3 results in total and YouTube 2. Their person searches took about 42 s each and timed out on Aleph, making that run partial. Web, news and jobs found nearly every kept fact.
- **Effect:** research takes seconds instead of about 70 s. Talks a contact gave on YouTube are no longer found.
- **Decided by:** Satwik · 23 Dec

### D100. Discovery looks back 7 days, not 2
- **Chosen:** Google News searches use `when:7d`, news items up to 168 hours old count, and two searches were added: seed rounds and "secures funding".
- **Why:** the shortlist has 10 slots, but the runs found only 6–12 candidates and shortlisted 2–9. Raising `shortlist_size` would have changed nothing.
- **Cost:** more Gemini calls in discovery, and up to 10 shortlisted companies × about 5 BetterFetch credits per run. Companies already seen are still skipped for 180 days (D31).
- **Decided by:** Satwik · 23 Dec

### D101. Free first: our scraper fetches pages, BetterFetch is the fallback
- **Chosen:** qualification fetches each page with our own scraper (polite, robots.txt, no credits). It falls back to BetterFetch when the free page fails for a reason BetterFetch may get past (timeout, blocked, 403, robots.txt, a page that needs JavaScript) or comes back under 500 characters. A 404 or 410 is final.
- **Why:** in 79 pages compared side by side (18–23 Dec), our scraper loaded 46 of the 49 pages BetterFetch loaded, and the final verdicts agreed on 33 of 36 companies. On 10 real pages checked on 23 Dec, 8 needed no BetterFetch.
- **Effect:** BetterFetch credits go only to fallbacks and to D102 checks. The side-by-side comparison is off while this is on, because it would repeat the same free fetch. Set `fetch.free_first: false` to go back.
- **Decided by:** Satwik · 23 Dec

### D102. A company is qualified only after BetterFetch confirms "Certified?"
- **Chosen:** before a company is marked qualified, every page the free scraper answered "Certified?" from is fetched again with BetterFetch, and that question is extracted again. If a certification is found, the company is dropped. The check appears in the evidence trail as "(checked with BetterFetch)".
- **Why:** in the comparison, the free scraper missed 2 certifications that BetterFetch found. Both were companies BetterFetch dropped as certified, but the free text alone would have qualified them, wasting Hunter credits and emails.
- **Cost:** usually 1–3 credits per qualified company, and nothing for dropped or flagged companies.
- **Decided by:** Satwik · 23 Dec

### D103. Companies are qualified 4 at a time
- **Chosen:** with free-first on, the qualify stage runs up to `fetch.company_workers` (4) companies at once. Each company's own pages stay in order, because the scraper waits 2 s between requests to the same site. All database writes happen on the stage's own thread. If credits run out, the flag is set at once, companies not yet started never start, and they wait for the next run, as before.
- **BetterFetch alone** (`free_first: false`) stays one company at a time, so "credits ran out → no further fetches" stays exact.
- **Decided by:** Satwik · 23 Dec

### D104. The worker runs draft jobs; GitHub Actions is the fallback
- **Chosen:** the Phase 4 worker checks for queued draft jobs every 2 s, on its own thread and database connection, and runs them. The dashboard starts the GitHub draft workflow only when the worker's heartbeat is older than 60 s, or when a job is still queued 30 s after it was created. The atomic claim means a job never runs twice.
- **Why:** most of a draft's 1–3 minutes was the GitHub runner starting up. Research now takes seconds (D99).
- **Needs:** the worker's host has the same settings as `draft.yml` (Gemini, database, Supabase storage, Brave). `agent.run_draft_jobs: false` turns it off.
- **Decided by:** Satwik · 23 Dec
