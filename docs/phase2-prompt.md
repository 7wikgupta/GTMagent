# Build: Phase 2: Research each qualified company, then draft a personalised email on request

## Context

This repo has Phase 1 of the Sprinto Lead Discovery pipeline (discover → qualify → find contacts → dashboard). Read `docs/DECISIONS.md` and the code first.

Phase 2 adds:

1. **Research:** for each qualified company with a contact, gather what has happened in the **last 30 days**, using the open-source `last30days` tool.
2. **Drafting on request:** a "Draft email" button per contact. Gemini writes one email grounded in the company's evidence, the fresh research and Sprinto's pitch.
3. **Saved drafts** that Phase 3 (review → safe send → capture) will use. **Do not build review, sending or capture now.**

---

## Step 0: Plan first, then confirm with me

Start in plan mode. Bring me the **Open decisions** (end of this prompt) in this format, and let me make each call:

| Option | What it is | Pros | Cons | Cost / limits | Failure modes |
|---|---|---|---|---|---|

Log every decision in `docs/DECISIONS.md` (chosen, rejected, why, who decided).

---

## 1. Research with last30days

**What it is:** https://github.com/mvanhorn/last30days-skill (MIT). It's an agent skill, but it also ships a script that runs headless: `python3 skills/last30days/scripts/last30days.py "<topic>" --emit=json`. It searches many sources from the last 30 days and scores results by engagement, relevance and freshness.

**How we use it:** not as an interactive Claude Code skill. **Run its script from our pipeline** and parse its JSON.

- Add it as a pinned dependency: a git submodule or a vendored copy at a fixed commit, never "latest". Record the commit in DECISIONS.md.
- **Before building, run it by hand on 2 real qualified companies** and show me:
  - the JSON shape
  - how long it takes
  - which sources returned anything
  - which sources need keys

  Don't guess its output format.
- **Sources, and the privacy line (a fixed rule, not a tuning choice). The rule is about what the person chose to publish, not the platform or the topic:**
  - **The company:** any source.
  - **The contact person:** anything **they published themselves, publicly, as an author or speaker**, on any topic and any platform: blog posts and essays (work or life in general), LinkedIn/X posts, talks, podcasts, GitHub, newsletters. An opener can respond to an **idea or opinion** they expressed ("your essay on saying no to good opportunities…").
  - **Always excluded for people, even if they wrote it themselves:** health, family and children, relationships, sexuality, religion, politics, home or location, personal finances, grief or personal hardship. These are sensitive topics (several are "special category" data under GDPR), and mentioning them in a cold email reads as surveillance.
  - **Also excluded:** content posted *about* them by others; private or semi-private accounts (e.g. a personal Instagram); photos.
  - The research step labels each person-related fact `authored_by_person: true/false` and `sensitive_topic: true/false`. **Code drops any fact that isn't authored by them or is sensitive**, before drafting.
  - At most one personal hook per email; the rest of the email stays about the company and Sprinto.
  - Don't store anything about the person beyond the facts actually used in a draft.
- **Free tiers only.** Turn on only sources that are free or within free limits. Ask me before using any keyed source (Brave web search, X, ScrapeCreators for LinkedIn). Log each source's usage per run, and stop using a source when its free limit is near.
- **No data sent to extra providers:** the tool can send topics and snippets to a "reasoning provider" for reranking if certain keys are in the environment. **Turn that off** and keep those keys out of the environment for this step. Gemini does our summarising.
- Run each company's research with a time limit. If it times out or fails, save what came back, mark `research_status = partial | failed`, and continue. Research failing must never block drafting.

**Turning results into usable facts:**
- Gemini reads the tool's JSON and outputs a structured list of `research_facts`. Each fact has: `text` (one sentence), `source_url`, `published_at`, `source_type`, `about` (company | person_professional), and `relevance` (to compliance/security/selling to bigger customers).
- Throw away any fact without a working source URL, or older than 30 days.
- Store facts in a `research_facts` table linked to the company. Keep the tool's raw JSON for 30 days for debugging, then delete it.

**When research runs (open decision 1):** either at the end of each daily run for newly qualified companies, or on demand when the "Draft email" button is clicked.

## 2. Sprinto's pitch (written by me)

- I'm attaching a first draft, `sprinto_pitch.yaml`. Copy it to `config/sprinto_pitch.yaml` as-is. **Do not add or reword Sprinto claims.** Fields:
  - `what_sprinto_does`
  - `value_points` (4, each with an id)
  - `proof_points` (claim, source, status)
  - `tone`
  - `banned_phrases`
  - `opt_out_line`
  - `sender_name_and_title`
- **Drafting must refuse to run while any field contains `CONFIRM` or `TODO`.** Show which fields on the dashboard. A proof point whose status still says CONFIRM must never be used in an email.
- **Choosing the angle happens in code, not in Gemini:**
  - Detect `signals` from the Evidence Map answers and research facts (rules in the yaml).
  - Pick the highest-priority signal; its `angle` is the value point.
  - Add the company's `stage_framing` and the contact's `contact_framing`.
  - Gemini gets exactly one angle, one framing and one ask, and writes around them. Save `signal_id`, `angle`, `stage` and `contact_level` on the draft.
  - Test the selection with fixtures: an enterprise-tier company gets `unblock_deals`; a company hiring a GRC lead gets `automated_evidence`; no signals gets the fallback.
- Add `value_point_id` and `proof_point_id` to each draft, so later we can see which pitch angles get edited or rejected most.

## 3. Drafting on request

- **Trigger:** a "Draft email" button on each contact of a qualified company, and on a flagged company once its flag is cleared and a contact is found. No automatic drafting.
- **Who can click it:** signed-in users with the `client` or `team` role (server-checked).
- **States:** `researching` → `drafting` → `pending` (ready for Phase 3 review) or `draft_failed`. Show progress on the dashboard; research can take a while.
- **Where research is used (all three are required):**
  1. **Choosing the angle:** research facts are an input to signal detection (e.g. a recent big-customer announcement → `enterprise_push`; a person's post about security questionnaires → `questionnaire_pain`).
  2. **The opener:** the first line responds to **one** research fact. Prefer something the contact published themselves; otherwise a company event from the last 30 days. Save it as `personalisation_hook` with its `research_fact_id`.
  3. **The bridge:** one sentence connecting that fact to the pain signal (why it matters for compliance now).
  - If research returned nothing usable, the opener uses an Evidence Map fact (e.g. open roles, the enterprise tier) and the draft is marked `personalisation = evidence_only`, so we can compare reply and edit rates later.
- **Email structure (in this order, under 150 words):**
  1. the opener (research fact)
  2. the bridge (fact → pain)
  3. one value point (the chosen angle, framed for stage and role)
  4. at most one confirmed proof point
  5. the stage's ask
  6. the opt-out line
- **Gemini call (structured output):** `subject`, `body`, `claims_used[]` (each claim → an evidence id or a research fact id), `personalisation_hook` (which fact the opening line uses, and why).
- **Inputs:**
  - the contact (name, role, level)
  - the company's Evidence Map answers with quotes
  - `research_facts` (most relevant first, at most ~8)
  - `sprinto_pitch.yaml`
  - the fixed rules
- **Checks in code before saving:**
  - every claim maps to a real evidence or research id
  - under 150 words
  - the contact's name is correct
  - the opt-out line is there
  - no banned phrases
  - no facts about the person outside the allowed professional sources

  On failure, retry once, then `draft_failed` with the reason.
- **Save the draft as locked:** this becomes Phase 3's "raw draft". Also save `prompt_version`, `model`, `research_fact_ids` and `evidence_ids`, so Phase 3 can trace and compare.
- Show the draft read-only on the company page with "Pending review". Phase 3 adds review actions.

## 4. Traceability: how every draft was made, line by line

Goal: for any draft, answer "where did each line come from, and why was it chosen?" without reading logs.

**a) Sentence-level sources (built into generation, not added after):**
- Gemini returns the body as an **array of sentences**, not one block of text. Each item has:
  - `text`
  - `role`: opener / bridge / value / proof / ask / opt_out
  - `sources[]`: each `{type: research_fact | evidence | value_point | proof_point | stage_framing | contact_framing | template, id}`
  - `why`: one short line, e.g. "opener uses the contact's own post, preferred over company news"
- Code joins the sentences into the email and **checks** each one:
  - every sentence with a factual claim has at least one research_fact or evidence source
  - each source id exists
  - opt_out and template lines match the yaml exactly

  A sentence that fails fails the draft (same retry rule).
- Store in a `draft_sentences` table: `draft_id`, `position`, `text`, `role`, `sources` (JSON), `why`.

**b) Decision trace (why this angle):**
- Every signal that was checked, whether it matched, and **the exact fact that triggered it** (id + quote).
- Which signal won and why (priority), or why the fallback was used.
- The stage framing and contact framing applied.

**c) Research trace (what was found, and what was thrown away):**
- `last30days` run id, commit, start/end time, the sources queried and how many results each returned.
- Every fact kept, and every fact dropped with the reason: no URL / older than 30 days / not written by the person / sensitive topic / low relevance.

**d) Generation trace:**
- The exact prompt sent to Gemini (fully rendered), `prompt_version`, `model`, settings, the raw response, tokens in/out, the result of each check, and any retries with the reason.
- Store a, b, c and d in a `draft_traces` table (one row per draft, JSON columns), linked to the draft.

**e) Screens** (mockups: https://claude.ai/artifact/9VLqoWse5d8rzBzhuVjVLT, row "Phase 2: research and drafting". Match their layout and states):
- **Contact row on the company page:** a "Draft email" button, then these states in place:
  - researching (shows which sources are done)
  - drafting (shows the chosen angle and why)
  - draft ready (subject, word count, "Open draft")
  - draft failed (reason + "Try again")
  - evidence only (little research found)
  - drafting not ready (pitch file has CONFIRM/TODO fields; client wording: "Our team is finishing setup for drafting")
- **Research and drafting run in the background,** not inside the web request. Vercel requests time out, and research can take 40+ seconds. The button starts a job, and the page polls (or refreshes) the job's status. The user can leave and come back.
- **Draft page: the full email comes first.** Show the email as the recipient would see it (subject, paragraphs, sign-off, opt-out). Under it, a button "Why this email? See where each line came from" switches to the breakdown view, and "Back to the full email" returns.
- **Breakdown view:** the email as a list of sentences, each with its role. Clicking a sentence shows, in a side panel, its `why` and its sources (quote, date, link). The panel's top shows the angle, the winning signal with its triggering fact, the stage and contact framing, and the other signals that also matched.
- **Internal trace page** (team role only): the full trace for a draft, in order:
  - summary: total time, research time, facts kept/dropped, tokens, checks
  - research: sources queried, and kept and dropped facts with reasons
  - signals table: all signals, priority, matched or not, the triggering fact, the winner
  - the angle and framing result
  - the prompt sent and Gemini's raw response (excerpt, with "Show full")
  - every check, pass or fail
  - the final sentences with their sources
- **Hide team-only links by role.** The "Full trace" link must not appear at all for client users, and the trace route returns 403 for them.
- For a fact dropped as a sensitive topic, the trace shows "(personal post, topic withheld)". **Don't store or show the sensitive text,** even to our team.
- Phase 3 tie-in: when a reviewer edits a draft, record **which sentences** changed. Then the feedback loop can report edit rates by sentence role and source type (e.g. "openers from company news get rewritten 3× more than openers from the person's own posts").

**f) Access and retention:**
- The client sees the "Why this email?" panel (sources and reasons). Rendered prompts, raw responses and dropped facts are **team only**.
- Dropped facts about people are deleted after 30 days. Facts used in a draft stay with the draft.

## Rules (fixed)

1. No sending of any kind in Phase 2.
2. Every fact in an email comes from stored evidence or a stored research fact with a source URL. Nothing invented.
3. About the person: only what they published themselves, publicly, as an author or speaker. Never sensitive topics (health, family, relationships, sexuality, religion, politics, location, finances, hardship).
4. No Sprinto claims beyond `sprinto_pitch.yaml`.
5. Free tiers only. Ask before enabling any keyed source.
6. Drafts are locked once saved.

## Engineering requirements

- **Tests:**
  - Parsing `last30days` JSON from a saved fixture, not a live call.
  - Fact filtering: drops anything without a URL or older than 30 days.
  - Traceability: a draft with a factual sentence that has no source fails; every saved draft has a complete trace; the trace page loads for a draft with no research results.
  - Claim check: an email with an unsupported claim fails.
  - The pitch-placeholder guard.
  - A research failure still lets drafting run on evidence alone.
- **End-to-end run:** research + draft for 2 real qualified companies. Show me the facts found, the drafts, and which fact each claim came from.
- Update the README: how `last30days` is installed and pinned, the sources enabled, and the env vars.

## Open decisions (present options, I decide)

1. **When research runs:** at the end of the daily run for newly qualified companies (ready when someone clicks; spends calls on companies nobody drafts for) vs on click (no waste; a slower first draft).
2. **Which free sources to enable,** and whether to get free-tier keys for Brave (web search) or others. Show what each adds, based on your 2-company test.
3. **Company facts in the email:** how many company research facts an email may use (the personal hook is capped at one).
4. Anything else that's ambiguous. **Ask, don't assume.**
