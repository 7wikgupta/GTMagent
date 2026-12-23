# Sprinto Lead Discovery

Every weekday at 8:00 AM IST the pipeline:
1. **Finds** Series A–C B2B software companies in funding news.
2. **Qualifies** each one with evidence against the Evidence Map.
3. **Finds** the right person to contact for each qualified company.
4. **Stores** a daily record that the dashboard shows.

```
discover ──► qualify ──► enrich_contacts ──► store 
 RSS +        BetterFetch      Hunter.io          Supabase Postgres + Storage
 Gemini       (+ shadow        (qualified only)        ▲
              scraper, logged                          │ reads
              for comparison)               Next.js dashboard on Vercel (Clerk sign-in)
```

| Part | Where it runs | Code |
|---|---|---|
| Pipeline (Python 3.12) | GitHub Actions cron `30 2 * * 1-5`, or your laptop | `pipeline/` |
| Dashboard (Next.js 16) | Vercel | `dashboard/` |
| Client config (Evidence Map, ICP, sources, limits) | read by both | `config/*.yaml` |
| Decision log | | `docs/DECISIONS.md` |

---

## 1. Setup

### Accounts you need
| Service | What for | Free tier notes |
|---|---|---|
| Supabase | Postgres + Storage | 500 MB DB, 1 GB storage. **Free projects pause after 7 days with no activity**; weekday runs keep yours active. |
| Clerk | Dashboard sign-in | 50k monthly retained users |
| Gemini API | Extraction | Paid key; model set in `GEMINI_MODEL` |
| BetterFetch | Page fetching | 1,500 pages/month, 3 concurrent |
| Hunter.io | Contacts | **50 credits/month ≈ 50 qualified companies/month** |
| Slack incoming webhook | Team alerts | optional |
| Gmail App Password | Team email alerts | optional; needs 2-Step Verification |

### Local install
```bash
# Pipeline
cd pipeline
uv sync                       # installs Python 3.12 deps (pip install uv first if needed)
cp ../.env.example ../.env    # fill in the values
uv run python -m pipeline migrate
uv run python -m pipeline check     # validates config and reaches every API (spends no credits)

# Dashboard
cd ../dashboard
npm install
cp ../.env.example .env.local       # only the dashboard values are needed
npm run dev                          # http://localhost:3000
```

### Let people sign in
Accounts work by email domain (D32). Anyone who signs in with an allowed domain gets that role:
```bash
cd pipeline
uv run python -m pipeline allow-domain sprinto.com client          # Sprinto users → client
uv run python -m pipeline allow-domain yourteam.com team            # your team → team (internal pages)
uv run python -m pipeline allow-domain you@school.org team          # one exact address (overrides its domain)
uv run python -m pipeline set-plan sprinto paid                     # unlock full run history (default: free)
```
Team users can also manage domains and plans in the dashboard, under **Organizations**.

---

## 2. Environment variables

All secrets come from env vars: `.env` locally, GitHub Secrets/Variables in Actions, and Vercel env for the dashboard. `.env.example` lists every variable.

| Variable | Pipeline | Dashboard | Notes |
|---|:-:|:-:|---|
| `DATABASE_URL` | ✓ | ✓ | Supabase **pooler** URL (IPv4). Pipeline: session pooler `:5432`; Vercel: transaction pooler `:6543`. |
| `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` | ✓ | ✓ | Raw page texts in Storage (bucket `raw-pages`, created automatically) |
| `GEMINI_API_KEY` | ✓ | | |
| `BRAVE_API_KEY` | ✓ | | Optional: web search for drafts. Skipped when missing. GitHub: Secret |
| `GEMINI_MODEL` | ✓ | | e.g. the newest GA Flash model on your key |
| `BETTERFETCH_API_KEY` | ✓ | ✓ | Dashboard uses it only for "Check balance" (server-side) |
| `HUNTER_API_KEY` | ✓ | ✓ | Dashboard uses it when a flag is cleared |
| `SHADOW_FETCHER_ENABLED` | ✓ | | `false` turns the shadow scraper off |
| `SLACK_WEBHOOK_URL` | ✓ | ✓ | Optional |
| `GMAIL_SMTP_USER`, `GMAIL_APP_PASSWORD`, `ALERT_EMAILS` | ✓ | | Optional; team only |
| `DASHBOARD_URL` | ✓ | | Link in alerts |
| `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`, `CLERK_SECRET_KEY` | | ✓ | |
| `COMPARISON_PASSWORD` | | ✓ | Extra password for the Fetcher comparison page |
| `GITHUB_DISPATCH_TOKEN`, `GITHUB_REPO` | | ✓ | Run now and Draft email buttons |
| `UPGRADE_CONTACT_URL` | | ✓ | "Contact us to upgrade" link |
| `SENDING_ENABLED` | | ✓ | Kill switch. Anything but `true` blocks every send |
| `TEST_INBOX_ADDRESS`, `TEST_INBOX_ALLOWLIST` | | ✓ | Where every reviewed email goes, and the addresses or `@domains` it may be. The allowlist changes only by redeploying |
| `SENDER_SMTP_USER`, `SENDER_SMTP_APP_PASSWORD` | | ✓ | The Gmail account that sends, and its App Password |
| `REPLY_TO_ADDRESS` | | ✓ | Optional; defaults to the sending mailbox |
| `GITHUB_FEEDBACK_WORKFLOW_FILE` | | ✓ | `feedback.yml`: writes lessons after a review |

---

## 3. Run the pipeline locally (fallback to GitHub Actions)
```bash
cd pipeline
uv run python -m pipeline run                 # full run (shortlist from config, default 10)
uv run python -m pipeline run --limit 3       # small batch
uv run python -m pipeline run --no-shadow     # skip the shadow scraper this run
```
Exit codes: `0` completed · `2` stopped (out of page credits) · `1` failed.

**Laptop schedule (macOS launchd)**, if GitHub Actions isn't available: create `~/Library/LaunchAgents/com.leads.pipeline.plist` with `StartCalendarInterval` Hour 8, Minute 0 (local IST) for Weekday 1–5, and `ProgramArguments` = `/bin/zsh -lc "cd '<repo>/pipeline' && uv run python -m pipeline run --trigger schedule"`. Load it with `launchctl load`. With cron: `0 8 * * 1-5 cd '<repo>/pipeline' && uv run python -m pipeline run --trigger schedule`.

---

## 4. GitHub Actions

1. Push this repo to GitHub.
2. **Settings → Secrets and variables → Actions**:
   - **Secrets:** `DATABASE_URL`, `GEMINI_API_KEY`, `BETTERFETCH_API_KEY`, `HUNTER_API_KEY`, `BRAVE_API_KEY` (optional), `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SLACK_WEBHOOK_URL`, `GMAIL_SMTP_USER`, `GMAIL_APP_PASSWORD`.
   - **Variables:** `GEMINI_MODEL`, `ALERT_EMAILS`, `DASHBOARD_URL`, `SHADOW_FETCHER_ENABLED`.
3. `.github/workflows/pipeline.yml` runs at 02:30 UTC Monday–Friday. It also has `workflow_dispatch`, so you can trigger it from the Actions tab, or with the dashboard's Run now button.
4. A run that stops for credits or fails exits non-zero. GitHub's failure email then notifies the repo owner.
5. The `concurrency` group means two runs never overlap.

`.github/workflows/ci.yml` runs the Python tests and the dashboard typecheck, lint and tests on every push.

---

## 5. Deploy the dashboard to Vercel

1. In Vercel, **Add New → Project**, import the repo, and set the **Root Directory** to `dashboard`. Keep "Include files outside the root directory" on, because the build reads `../config/*.yaml`.
2. Add the dashboard env vars from the table above.
3. In Clerk:
   - Enable **Email code** or **Email link** sign-in.
   - Add your Vercel domain.
   - Set the sign-in URL to `/sign-in`.
4. Deploy.

**Run now token:** at GitHub → Settings → Developer settings → **Fine-grained tokens**, create a token for **this repository only** with **Actions: Read and write**. Put it in Vercel as `GITHUB_DISPATCH_TOKEN`, with `GITHUB_REPO=owner/name`. When the token expires, the button shows "GitHub token expired" and a Slack alert is sent.

**Access:**
- Roles are enforced on the server: every page and API route checks the user's role in the database.
- A `client` user who opens `/internal/*` gets a 403, from pages and APIs alike.
- The Fetcher comparison page also needs `COMPARISON_PASSWORD`.

---

## 6. Edit the Evidence Map

`config/evidence_map.yaml` defines "enough evidence". Each question has:
- `where_it_lives`: the pages to check, in order. `link_match` finds the real link on the homepage before falling back to `path`.
- `fetch_limit`: successful fetches the question is worth. **The homepage counts** (D6).
- `extract`: the facts Gemini pulls, each with an exact quote. Facts whose quote isn't on the page are discarded.
- `sufficient_when`: what counts as an answer (`any`/`all` of `non_empty`, `equals`, `in`, `gte`, `lte`).
- `if_unanswered`: `qualify_with_flag` (qualified, rank 2) · `manual_review` (flagged, rank 3) · `drop`.
- `short_circuit`: an answer that ends the assessment (→ dropped).
- `absence_is_answer`: a fetched page that names nothing counts as "No". This is used for certifications (D38).
- `global.extra_page_cap`: at most N fetches after the homepage per company (default 4).

Other config:
- `config/icp.yaml`: the Stage 1 rubric, the POC hierarchy (title regexes, tried in order), the fallback and the Hunter filters.
- `config/sources.yaml`: RSS feeds and Google News queries. Add any feed as `kind: rss`.
- `config/pipeline.yaml`: shortlist size, re-discovery window, timeouts, thresholds and retention.

Check a change with `uv run python -m pipeline check`. An invalid config fails before any credits are spent. The dashboard copies the parts it needs at build time (`npm run build` / `npm run dev`).

---

## 7. How statuses are decided

- **Rules, not the model:** Gemini only extracts facts with exact quotes; deterministic code applies the rules (D7).
- **Dropped:** already certified, or not B2B SaaS (short-circuit).
- **Qualified, rank 1:** every question answered. **Rank 2:** qualified with flags (e.g. stage not confirmed). Both get a Hunter lookup.
- **Flagged, rank 3:** needs manual review. No Hunter lookup until a Sprinto user clears the flag; the dashboard then looks up the contact right away.
- **Waiting for credits:** BetterFetch ran out. These companies are never flagged or dropped for pages that weren't fetched, and they are processed first on the next run.
- **Queued:** shortlisted but not assessed yet (or an assessment error; retried up to 3 times, then flagged).
- **Contact pending:** qualified, but Hunter had no credits; retried on the next run.
- **People's changes stick:** a status a person set is never overwritten by a run. Every change is in `status_changes`.

## 8. Research and email drafts (Phase 2)

"Draft email" on a company page creates a job and starts `.github/workflows/draft.yml`:

1. **Research:** the last 30 days, about the company and the contact's own public work.
2. **Angle:** code picks it from `config/sprinto_pitch.yaml`, by signal priority.
3. **Draft:** Gemini writes one email. Every line is checked against its source; one retry, then it fails.
4. **Save:** the draft is locked, with a full trace (**Draft traces**, team only).

Phase 2 sends nothing; section 9 covers review and sending.

- **Before the first deploy with Phase 2:** apply the migration (`uv run python -m pipeline migrate`) *before* the dashboard goes live, because company pages read the new tables.
- **Pitch file:** drafting is blocked while any field except a proof point says `CONFIRM` or `TODO`. To use a proof point, set its `status` to start with `confirmed`. The repo is public, so the file is too.
- **Where it runs:** the Phase 4 worker picks up draft jobs within seconds; GitHub Actions (`draft.yml`) runs them when the worker is offline (D104).
- **Sources:** job boards (through last30days), Google News, and Brave web search if `BRAVE_API_KEY` is set. Hacker News and YouTube were dropped (D99). Change them under `research:` in `config/pipeline.yaml`. Usage is counted in the `source_usage` table.
- **last30days** is copied into `pipeline/vendor/last30days`, pinned to the commit in its `PINNED` file. There's nothing to install. To update it, replace `scripts/` with the new commit's, change `PINNED`, and rerun the tests: we read its raw JSON, which can change between versions.
- **Privacy:** about a contact, only things they published themselves, never sensitive topics. Unused facts about people and all raw results are deleted after 30 days.
- **Run one by hand:** `uv run python -m pipeline draft --job <draft_jobs id>`

---

## 9. Review, send to the test inbox, capture (Phase 3)

**Drafts to review** lists pending drafts. On a draft, a reviewer can approve, edit or reject, and can change the recipient.

- **No email reaches a real contact.** Every send goes to the test inbox, and three things enforce it:
  - The recipient is rewritten.
  - A final guard (`dashboard/src/lib/mail/guard.ts`) checks every message just before it goes out.
  - The `SENDING_ENABLED` kill switch.

  The email itself carries no test marker. `To` shows the intended person's name with the test inbox's address. The real address stays in the database.
- **Edits are checked before sending:**
  - Sending is blocked if the opt-out line, the sender line or the contact's name is missing, a banned phrase is used, or the email is too long.
  - A line with a number, date or name that isn't in the research gets a warning.
  - The checks live only in `dashboard/src/lib/review/` (D72).
- **Every review is stored.** `feedback_records` keeps who reviewed, their role, a reason and note (required unless the draft was approved untouched), the final text and a 0–100 disagreement score. The raw draft is never changed.
- **Lessons:** `.github/workflows/feedback.yml` has Gemini write a one-sentence lesson from the reason and note, then embeds it. Small edits that don't change the meaning are cosmetic: they get no lesson and are never retrieved.
- **Retrieval:**
  - It finds up to 3 past lessons for a new draft: same contact level, last 90 days, by both meaning and exact words. Client lessons come first.
  - Phase 3 only logs them. Using them in drafting is next phase (D75).
  - Team pages: **Lessons** (correct lessons, label edits as signal or noise) and **Retrieval** (why each lesson was picked, and relevance judgments).
- **Redraft:** after a reject, "Draft again with this feedback" writes one more draft, with the reason and note. At most 2 drafts per contact.
- **Test inbox:** shown on **Runs & credits** (team only). It can be changed there, but only to an address on the allowlist. Every change is logged.
- **Before the first deploy with Phase 3:** apply the migration (`uv run python -m pipeline migrate`). It installs `pgvector` and changes `drafts`.
- **Run by hand:**
  - Lessons: `uv run python -m pipeline feedback --lesson <feedback_records id>`. Pending lessons are also swept on every call.
  - Retrieval for one draft: `uv run python -m pipeline feedback --retrieve <draft id>`.

---

## Public live board

`/live` is a read-only, logged-out view for demos. It polls `/api/live` every 3 seconds and shows masked contact emails only. Sections whose tables aren't in the database yet show "Coming online". Phase 4's tables are in `004_live.sql`, and their types in `dashboard/src/lib/live/types.ts`. Apply only Phase 3 with `uv run python -m pipeline migrate --upto 003`.

---

## 10. Tests
```bash
cd pipeline && uv run pytest        # rules, loop, credits, drafting, lessons, retrieval (embedded Postgres)
cd dashboard && npm test            # role guards, edit checks, score, send guard, review flow (embedded Postgres via uv)
```
No test makes a real network call.
