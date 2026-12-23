# Decision log: Sprinto Lead Discovery (Phase 1)

Every significant choice: what was picked, what was rejected, why, and what we gave up.
**Decided by** shows whose call it was:
- **Satwik**: your call.
- **Satwik (Claude's rec)**: you accepted Claude's recommendation.
- **Claude, unconfirmed**: Claude's default or interpretation, which you haven't confirmed yet. Confirm or overturn these before the build.

Format: Decision · Options · Chosen · Why · Tradeoffs accepted · Decided by · Date

---

## Scope and architecture

### D1. Build Phase 1 only
- **Options:** whole workflow now · discovery, qualification and contacts now, outreach later
- **Chosen:** Phase 1 only (discover → qualify → find contacts → store → dashboard). No drafting or sending.
- **Why:** the next class session covers outreach drafting.
- **Tradeoffs:** the data model has to reserve fields for Phase 2 (`outreach_status`) without building it.
- **Decided by:** Satwik · 16 Dec

### D2. A working product, built to be sold
- **Options:** class demo · working pipeline · code skeleton
- **Chosen:** a working pipeline, end to end, as if it will be sold.
- **Why:** the build should be good enough to sell.
- **Tradeoffs:** more engineering (error handling, auth, logging, tests) than a demo needs.
- **Decided by:** Satwik · 16 Dec

### D3. Pipeline on GitHub Actions, dashboard on Vercel
- **Options:** everything on Vercel · pipeline on GitHub Actions and dashboard on Vercel · pipeline on the laptop
- **Chosen:** the pipeline runs on GitHub Actions (with the laptop as fallback), and the dashboard is on Vercel.
- **Why:** you chose Vercel and GitHub Actions. Claude's reasoning for the split: Vercel functions have time limits that a loop scraping 10 companies would hit.
- **Tradeoffs:** two deployments to keep in sync. GitHub's scheduled runs can start late.
- **Decided by:** Satwik (the platforms); Claude, unconfirmed (the split) · 16 Dec

### D4. Run at 8 AM IST on weekdays
- **Chosen:** cron `30 2 * * 1-5` (UTC).
- **Why:** the map says 8 AM on weekdays. **IST is Claude's assumption.**
- **Decided by:** Claude, unconfirmed · 16 Dec

---

## Qualification logic

### D5. The Evidence Map is config, not code
- **Options:** rules written in code · rules in a config file
- **Chosen:** `config/evidence_map.yaml`
- **Why:** a client can change the questions, pages, limits and rules without a code change. This matters for selling to more than one client.
- **Tradeoffs:** the config format has to be validated, and a bad config can break a run.
- **Decided by:** Claude, unconfirmed · 16 Dec

### D6. Loop limit: 4 extra pages per company
- **Chosen:** at most 4 fetches after the homepage, plus each question's own limit.
- **Open point:** does the homepage count toward a question's limit? Claude reads it as not counting. **Check with the instructor.**
- **Decided by:** Satwik (the limit of 4); Claude, unconfirmed (homepage not counted) · 16–17 Dec

### D7. Gemini extracts facts, code decides the status
- **Options:** ask Gemini "does this company qualify?" · Gemini extracts facts and quotes, and rules in code decide
- **Chosen:** extract, then decide in code. Any fact whose quote isn't actually in the page text is thrown away.
- **Why:** every status can be explained and tested, and made-up facts get caught.
- **Tradeoffs:** a fixed answer format and rule code to maintain; misses facts that are worded in unusual ways.
- **Decided by:** Claude, unconfirmed · 16 Dec

### D8. Keep dropped and flagged companies, with a mark
- **Chosen:** store every shortlisted company with a status: `qualified`, `flagged`, `dropped`, `waiting_for_credits` or `contact_pending`.
- **Why:** you can see and fix everything the system rejected.
- **Decided by:** Satwik · 16 Dec

---

## Data sources

### D9. Sources, given what we have access to
- **Chosen:** TechCrunch and Google News RSS for discovery. Dealroom is left as a slot to add later (no access). G2, Indeed and Wellfound are disabled (they block scrapers; scraping them breaks their terms). Greenhouse, Lever and Ashby public job-board APIs are used to count open roles.
- **Why:** use what works legally with the access we have.
- **Tradeoffs:** fewer discovery sources, so Stage 1 may surface fewer companies.
- **Decided by:** Satwik (the access situation); Claude, unconfirmed (the substitutions) · 16 Dec

### D10. Hunter on the free tier, guarded
- **Chosen:** check the remaining quota every run, never spend on dropped companies, and mark companies `contact_pending` when credits run out.
- **Tradeoffs:** the free tier likely can't cover ~200 lookups a month. Expect contacts to be pending.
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
- **Chosen:** BetterFetch drives everything the client sees. Our scraper fetches the same pages alongside it, and its output is only logged for comparison.
- **Why:** reliable results for the client now, plus real data to decide later whether our own scraper is good enough.
- **Tradeoffs:** every page uses a credit (~1,100 of 1,500 free a month at worst). Gemini costs roughly double. The client's results depend on an outside service.
- **Decided by:** Satwik · 17 Dec

### D13. The shadow follows BetterFetch's path
- **Options:** the shadow fetches the same pages BetterFetch's loop chooses · two independent loops
- **Chosen:** same pages.
- **Why:** a clean page-by-page comparison.
- **Tradeoffs:** we never see the final status our scraper would reach on its own.
- **Decided by:** Claude, unconfirmed (Claude's reading of "run side by side") · 17 Dec

### D14. When BetterFetch fails on a page: skip it, never fall back to our scraper
- **Chosen:** skip the page and note the reason in the evidence trail.
- **Why:** everything the client sees comes from one source.
- **Tradeoffs:** more companies get flagged when sites block BetterFetch.
- **Decided by:** Satwik · 17 Dec

### D15. When credits run out: stop and queue
- **Chosen:** stop all fetching. Unfinished companies become `waiting_for_credits` (never flagged or dropped). The run is marked "Stopped: out of credits". Waiting companies go first on the next run.
- **Why:** never give a company a wrong status because pages weren't fetched.
- **Decided by:** Satwik · 17 Dec

---

## Alerts and operations

### D16. Neutral wording for the client, full detail for the team
- **Chosen:** the client sees "Daily scraping limit reached… our team has been notified." The team sees the balance, vendor names and top-up links.
- **Why:** showing the client vendor names and a "Top up" button reveals your setup and makes it look like the fix is their job.
- **Decided by:** Satwik (Claude's rec) · 17 Dec

### D17. Alerts go to the team only, on Slack and email; email only if free
- **Options for email:** Resend free tier · Gmail SMTP · drop email
- **Chosen:** Slack plus email, sent to the team only. Resend's free tier is the default; email is dropped if it needs a paid plan.
- **Open point:** Resend's free tier likely needs a verified domain to reach several team addresses. The fallback is Gmail SMTP.
- **Decided by:** Satwik (channels, recipients, the free-only rule); Claude, unconfirmed (Resend as the default) · 17 Dec

### D18. Build the Run now button, with safeguards
- **Chosen:** internal view only. A server route triggers the GitHub workflow using a token limited to this one repo. No two runs can overlap. The button is disabled when credits are 0 or a run is in progress. A clear error is shown when the token expires.
- **Tradeoffs:** a token stored in Vercel, which expires and has to be renewed.
- **Decided by:** Satwik · 17 Dec

---

## Product and access

### D19. Sprinto can clear flags and change any status, and every change is logged
- **Chosen:** clearing a flag makes the company qualified and triggers the contact lookup. Any status can be changed. Every change is logged with who, when, from what to what, and a note. The daily run never overwrites a status a person set.
- **Open point:** "any status" is Claude's reading of "change a status".
- **Decided by:** Satwik; Claude, unconfirmed (the scope of "any") · 18 Dec

### D20. Run history: latest run free, older runs paid
- **Chosen:** the latest run is shown in full. Older runs are locked and blurred, with "Contact us to upgrade". Each client organization has a `plan` field; there's no payment system yet.
- **Added by Claude:** the server sends placeholder rows to free-plan clients, never the real data blurred in the browser, because a blur can be removed with the browser's developer tools.
- **Decided by:** Satwik (the paywall); Claude, unconfirmed (the placeholders) · 18 Dec

### D21. Real accounts with roles, not shared passwords
- **Options:** two shared passwords · real accounts with roles
- **Chosen:** each person signs in with their own email, with a `client` or `team` role, checked on the server.
- **Why:** status changes can be traced to a person, and access can be removed person by person.
- **Tradeoffs:** more to build, plus a login service to choose (still open).
- **Decided by:** Satwik · 18 Dec

### D22. Hide empty status filters
- **Chosen:** a filter only appears when at least one company has that status.
- **Decided by:** Satwik · 18 Dec

---

## Still open (Claude Code will present options)
- **Stack:** one TypeScript codebase, or a Python pipeline with a Next.js dashboard
- **Database:** Neon, Supabase or another
- **Login service** for accounts and roles
- **News queries,** and how to get a company's domain from an article
- **Visual design:** shadcn/ui, matching Sprinto's brand, a dashboard library, or the mockup as the reference
- **Phase 2:** for a flagged company with no contact, block drafting and sending, or allow drafting and block sending?
- **Confirm or overturn every "Claude, unconfirmed" entry above**

---

## Phase 3: review, safe send, capture (21 Dec)

### D23. Phase 3 scope: review screen, test-inbox sending, capture
- **Chosen:** build the class brief's three pieces. Retrieve, Apply and the weekly Measure view come later, but every field they need is captured now.
- **Decided by:** class brief; Satwik ("tuning and decisions are up to us") · 21 Dec

### D24. Fixed safety rules for sending
- **Chosen:** the server rewrites every recipient to `TEST_INBOX_ADDRESS`, refuses to send if it's missing, checks the recipient list right before every provider call, has a kill switch, and sends each draft at most once.
- **Why:** the contacts are real people found by Hunter, so one bug could email a real compliance lead.
- **Decided by:** Claude, unconfirmed · 21 Dec

### D25. The raw draft is never changed, and every send has a capture record
- **Why:** if the raw draft can be overwritten, the before-and-after diff means nothing.
- **Decided by:** Claude, unconfirmed · 21 Dec

### D26. Per-draft score computed at capture time
- **Chosen:** approved untouched = 0, edited = share of words changed × 100, rejected = 100, following the class formula. Word-level is the default; character-level is still an open option.
- **Decided by:** class formula; Claude, unconfirmed (word-level) · 21 Dec

### D27. Rich context and review time captured
- **Chosen:** store contact role, POC rung, stage, signals, evidence, prompt version, model, reviewer role and review time.
- **Why:** later phases can match records by kind of case, and quick blanket approvals become visible (approving untouched scores 0, which rewards rubber-stamping).
- **Decided by:** Claude, unconfirmed · 21 Dec

### Still open for Phase 3
- Test inbox and email provider (free tiers only)
- Who reviews: Sprinto, our team, or both with the role logged
- Edit measure: word-level or character-level

### D28. Capture the why: reviewer's reason + compulsory note + AI-written lesson
- **Options:** reviewer states it · AI infers it · both
- **Chosen:** both. Every edit and reject needs a reason button **and** a written note (at least 5 words). Gemini then turns them into a one-line lesson, labelled `inferred` and correctable by our team.
- **Why:** a before-and-after pair shows what changed, not why. Lessons are short (~25 tokens), so they scale better than full email pairs in the drafting prompt.
- **Tradeoffs:** more friction for reviewers. **Risk:** reviewers may approve drafts untouched just to avoid writing a note, which pushes the disagreement score toward 0. Watch the share of untouched approvals and review times.
- **Decided by:** Satwik (both, notes compulsory); Claude, unconfirmed (5-word minimum, reason list) · 21 Dec

### D29. Hybrid retrieval from the start
- **Options:** a plain filter (same contact level, newest first) until a few hundred records · hybrid from the start
- **Chosen:** hybrid. Gemini embeddings in pgvector + Postgres full-text, merged with Reciprocal Rank Fusion, filtered by contact level and the last 90 days. Returns up to 3 lessons. Built and tested in Phase 3; applied to drafting next phase.
- **Why:** no rebuild later.
- **Tradeoffs:** with under ~100 records in month one, it will barely outperform a plain filter. An embedding call per record. pgvector must be supported by the chosen database.
- **Decided by:** Satwik · 21 Dec

---

## Phase 2: research and drafting (21 Dec)

### D30. Build Phase 2 separately, before Phase 3
- **Options:** a separate Phase 2 · fold drafting into Phase 3
- **Chosen:** separate. Phase 3 can't start until drafts exist.
- **Decided by:** Satwik · 21 Dec

### D31. Sprinto's pitch is written by Satwik in a config file
- **Options:** written by Satwik · pulled from Sprinto's website
- **Chosen:** written by Satwik in `config/sprinto_pitch.yaml`. Drafting is blocked until it's filled.
- **Why:** no invented claims about Sprinto.
- **Decided by:** Satwik · 21 Dec

### D32. Draft on request, not automatically
- **Options:** automatic · on request
- **Chosen:** a "Draft email" button per contact.
- **Tradeoffs:** fewer drafts means less data for the feedback loop, so the disagreement score will take longer to reach its minimum count per week.
- **Decided by:** Satwik · 21 Dec

### D33. Research with last30days for personalisation
- **Chosen:** run last30days headless (script with JSON output, pinned to a commit), not as an interactive skill. Gemini turns the results into dated facts with source links. Every claim in an email must link to evidence or a research fact.
- **Decided by:** Satwik (the tool); Claude, unconfirmed (headless use, pinning, facts with source links) · 21 Dec

### D34. The person: what they published themselves; never sensitive topics
- **Options considered:** banning personal platforms (too blunt) · work-related content only (too rigid: misses essays people write on life in general) · anything they published themselves, minus sensitive topics
- **Chosen:** for the contact, anything they published publicly as an author or speaker (blogs, essays, posts, talks, podcasts), on any topic. Excluded: health, family, relationships, sexuality, religion, politics, location, finances, hardship; content posted by others about them; private accounts; photos. Checked in code. At most one personal hook per email.
- **Why:** an essay someone chose to publish is meant to be read and responded to, as an SDR would. Sensitive details read as surveillance, and several are special-category data under GDPR.
- **Decided by:** Satwik (the broader scope); Claude (the sensitive-topic exclusions, a fixed rule) · 21 Dec. Revised twice the same day after Satwik's pushback.

### Still open for Phase 2
- When research runs: at the end of the daily run, or on click
- Which free sources to enable, and whether to get a free Brave key
- How many company research facts per email (personal hook capped at one)

### Test inbox can be changed from the dashboard, within an allowlist (23 Dec)
- **Options:** environment variable only · free-text dashboard setting · dashboard setting + allowlist
- **Chosen:** a team-only dashboard setting, restricted to addresses or owned domains in `TEST_INBOX_ALLOWLIST` (env var). Whole public email domains can never be allowlisted, only exact addresses. Every change is confirmed, logged and posted to Slack, with a "Send test email" check. The send-time guard re-checks the allowlist.
- **Why:** quick to change without a redeploy, and a mistyped or pasted address can't reach a real person.
- **Decided by:** Satwik (changeable from the dashboard); Claude, unconfirmed (allowlist rules, ban on public domains) · 23 Dec

### Default test inbox (23 Dec)
- **Chosen:** a real inbox, not a sandbox service. Its address (written here as `inbox@example.test`) is kept out of the repo. It's the starting value and the only allowlisted address, stored in env settings only and never committed.
- **Tradeoffs:** test emails show the prospect's name (in the To line and greeting) and company details, so anyone with access to this inbox sees that data. Deliverability (spam filtering) depends on how the sender is set up.
- **Decided by:** Satwik · 23 Dec

### Test emails are identical to real ones: no test markers (23 Dec)
- **Options:** a visible "[TEST] Intended for…" banner · send exactly what a real recipient would get
- **Chosen:** exact email. No banner, subject prefix, footer or custom header. The `To` header shows the intended recipient's name with the test inbox's address. The real address is stored only in the database. Isolation comes only from the allowlisted destination and the send-time guard.
- **Why:** the test inbox is a graded simulation inbox, so it must receive exactly the email a real prospect would.
- **Tradeoffs:** nothing in the email itself shows it was a test, so a forwarded copy looks real. The database record is the only proof of who it was meant for.
- **Decided by:** Satwik · 23 Dec
