# Build: Phase 3: Review, safe send, and capture (start of the feedback loop)

## Context

This repo has the Sprinto Lead Discovery pipeline: Phase 1 (discover → qualify → find contacts → dashboard) and Phase 2 (outreach email drafts). Read `docs/DECISIONS.md` and the code before planning.

Phase 3 builds three things:

1. **A screen to review:** approve, edit, or reject each draft in place.
2. **A safe delivery path:** send only the approved ones, routing straight to a test inbox.
3. **The feedback loop's capture:** save every edit as a structured before-and-after pair.

**Apply learns from two inputs, and Phase 3 must capture for both:**
1. **The writing loop (this phase):** how reviewers changed drafts (edits, reasons, notes, lessons).
2. **The outcome loop (next phase):** what recipients did: replies parsed and classified by intent, positive outcomes traced back to the prompt variation that produced the email, and meetings booked with verified leads.

Lessons from both feed future drafts. Phase 3 builds neither the outcome loop nor Apply, but **every sent email must be traceable to its variation**, so outcomes can be attributed later.

Later phases will use what we capture here: finding similar past corrections (Retrieve), putting them into the drafting prompt (Apply), and a weekly disagreement score (Measure). **Do not build those now**, but capture everything they will need (see "Capture").

---

## Step 0: Plan first, then confirm with me

Start in plan mode.

1. **Build on Phase 2 as it actually exists.** Read `docs/phase2-prompt.md`, `docs/DECISIONS.md` and the Phase 2 code (`drafts`, `draft_sentences`, `draft_traces`, `research_facts`, `draft_jobs`, `config/sprinto_pitch.yaml`, `drafting/checks.py`). Tell me the real schema before planning. **If Phase 2 isn't merged and working, stop and tell me.** Don't rebuild drafting.
   - **Reuse, don't duplicate:** the locked Phase 2 draft *is* the raw draft. Reference it by `draft_id`; don't keep a second copy that could drift. Reuse Phase 2's role checks, team-only route protection (the same approach Phase 2 used for its 403s), background-job pattern, and email/alert provider where they fit.
   - **Number decisions after the last entry in `docs/DECISIONS.md`.** Don't reuse numbers.
2. Bring me the **Open decisions** (end of this prompt) in this format, and let me make each call:

| Option | What it is | Pros | Cons | Cost / limits | Failure modes |
|---|---|---|---|---|---|

3. Log every decision in `docs/DECISIONS.md` (chosen, rejected, why, who decided).

---

## The feedback loop, as it applies to Phase 3

| Box | Decision |
|---|---|
| **Act** | Gemini drafts one outreach email (subject + body) per contact found by Hunter, for Sprinto to send to that company's compliance/security lead. |
| **Signal** | The reviewer approves untouched, edits inline then sends, or rejects. **Every edit and every reject needs a reason button and a written note** (why the change was made). Only approved and edited drafts move on to sending. |
| **Capture** | Each time: the raw draft exactly as generated, the final version sent (or the rejection), **why** (reason + note from the reviewer, plus a one-line lesson Gemini writes from them), and the context it applies to (see "Capture"). |
| **Store** | In our Postgres, in a `feedback_records` table, one row per reviewed draft. |
| **Retrieve** | **Hybrid retrieval, built now:** up to 3 past edited/rejected records per new draft, same contact level, last 90 days, ranked by meaning (embeddings) + exact words (full-text), merged. Built and tested in Phase 3; plugged into drafting next phase. |
| **Apply** | *Next phase.* Retrieved **lessons** (one line each, not full emails) go into a "Past corrections from Sprinto's reviewers" section of the drafting prompt. Store `prompt_version` now so we can tell which change helped. |
| **Measure** | *Later phase for the weekly view*, but **compute and store each record's score now**: approved untouched = 0, edited = share of words changed × 100, rejected = 100. |
| **Rules** | Fixed, never learned from records (see "Rules"). |

---

## 1. Review screen

- **Who can review:** signed-in users only, with roles checked on the server (see open decision 3).
- **Queue:** a "Drafts to review" page listing pending drafts with company, contact name + role, subject, and age. Filters: pending / sent / rejected. Hide empty filters (existing rule).
- **Each draft, reviewed in place.** It extends Phase 2's draft page (full email first, "Why this email?" breakdown second); it doesn't replace it. The reviewer can open the breakdown before deciding.
- **Editing:** the reviewer edits the full email text (subject + body) in place, not sentence by sentence. On save, map the edit back to Phase 2's `draft_sentences` (see Capture).
- **Changing the recipient before sending:** the "To" line is editable. Two cases:
  - **Same person, different address** (e.g. Hunter's guess was wrong): edit the email address only. Check the format, and warn if the domain isn't the company's domain.
  - **A different person:** edit name, role and email together. The greeting must then match the new name, so the name check uses the new recipient and blocks sending until the greeting is updated.
  - Keep Hunter's original contact unchanged on the contact record. Store the reviewer's version on the capture record: `original_recipient`, `final_recipient`, `recipient_change` = none / address_only / different_person. A recipient change requires a reason and a note, like any edit.
  - **In Phase 3 the email still goes only to the test inbox,** whatever the recipient is changed to. The *final* intended recipient is stored in the capture record.
  - A recipient change is a lesson about **who to contact** (contact finding), not about how the email was written. Don't add it to the text diff score. Count it separately, so we can see how often Hunter/role selection is wrong.
- **Edited text is re-checked before it can be sent,** with Phase 2's checks where they apply to human text:
  - **Block sending** if the opt-out line was removed or changed, the sender line is missing, the recipient's name is wrong, a banned phrase was added, or the text is over the word limit.
  - **Warn, don't block,** when the reviewer adds a new factual claim (a number, a company name, a date) not in the draft's sources: "This line isn't from the research or evidence. Make sure it's true." Record that a warning was shown and whether the reviewer kept the line.
  - Header: recipient name, role, company, and a link to the company's evidence trail.
  - Subject and body shown as text; **Edit** turns them into editable fields in the same spot (no separate page).
  - Three actions:
    - **Approve & send** (only when the text is untouched).
    - **Save edits & send** (replaces Approve once the text is changed; "Discard edits" restores the raw draft).
    - **Reject**: requires a reason chip **and** a written note.
  - **Why, for every change:** when the reviewer edits or rejects, they must pick a reason (too generic / wrong tone / factually wrong / too long / wrong angle / wrong person / other) **and write a note explaining why**. The send/reject button stays disabled until both are filled. Approving untouched needs no note.
  - Notes need at least 5 words. Block one-word filler ("ok", "fixed", "changed") with a short message: 'Say why, so future drafts learn from it.'
  - A clear line under the actions: **"Test mode: this email goes to the test inbox, not to {contact}."**
- **Statuses:** `pending` → `sent_approved` / `sent_edited` / `rejected`, plus `send_failed` (with a retry button).
- **Two reviewers on the same draft:** use a version check so the second submit is refused with "Already reviewed by {name}", never a double send.
- Record when the reviewer opened the draft and when they submitted (for review time).

## 2. Safe delivery path (test inbox only)

Everything here runs **on the server**, never in the browser.

- Send only drafts whose status is `sent_approved` or `sent_edited`, triggered by the reviewer's action. Nothing sends automatically.
- **Recipient rewrite, always:** whatever address the draft has, the email goes to **the current test inbox**. If no test inbox is set, **refuse to send** and show an error. Never fall back to the real address.
- **The test inbox can be changed from the dashboard, but only to an approved address:**
  - A team-only setting on the internal "Runs & credits" page: "Test inbox: [address] [Change]". Client users can't see or change it.
  - **The allowlist lives in an env var, not in the dashboard:** `TEST_INBOX_ALLOWLIST`, comma-separated. Each entry is either a full address (`someone@gmail.com`) or a domain we own (`@ourtestdomain.com`). **A whole public email domain (gmail.com, outlook.com, yahoo.com…) can never be on the list as a domain, only as exact addresses**, otherwise any Gmail user could become the "test inbox". Refuse such entries when the app starts.
  - Saving a new address: check it against the allowlist. If it isn't on it, refuse with "Not an approved test address. Ask someone with deploy access to add it." Ask "Send all test emails to {address}?" before saving.
  - A **"Send test email"** button sends a one-line check email to the address, so the team can confirm it arrives.
  - Every change is logged: who, when, old → new. Changes show on the Runs & credits page and are posted to the team Slack channel.
  - `TEST_INBOX_ADDRESS` (env) is the starting value if no address has been set in the dashboard.
  - **Starting values:** `TEST_INBOX_ADDRESS=inbox@example.test` and `TEST_INBOX_ALLOWLIST=inbox@example.test` (an exact address). Set them in Vercel and GitHub settings only. **Don't commit the real address** to the repo; `.env.example` uses a placeholder.
- **Final guard right before the provider call:** a function that checks the outgoing recipient list is exactly one address, that address is the current test inbox, **and it is still on the allowlist at send time** (no CC/BCC/extra recipients). Otherwise it throws. Every send path must go through it.
- **Kill switch:** `SENDING_ENABLED=false` blocks all sends.
- **The email that arrives must be exactly what a real recipient would get.** The test inbox is a graded simulation inbox, so:
  - **No** "[TEST]" banner, no subject prefix, no footer note, and no custom headers (e.g. `X-Intended-Recipient`) that hint it's a test.
  - Subject, body, sign-off and opt-out are exactly the approved or edited text.
  - The `To` header shows the intended recipient's **name** with the test inbox's **address** (e.g. `Priya Nair <inbox@example.test>`), so it reads as addressed to them while delivery stays isolated.
  - The intended recipient's real address is stored **only in our database** (capture record), never in the email.
  - Matching an email to its record uses our stored `Message-ID`, not anything visible in the email.
- **No double sends:** use an idempotency key per draft (e.g. the draft id) with the provider, and lock the draft while sending.
- **Authenticated sending:** send through the provider's API with a key from env, never through an open relay, and with a verified sender. If the provider needs a verified domain, tell me in the plan.
- Store the provider's message id, send time and status. On a provider error, mark `send_failed`, keep the final text, and let the reviewer retry.

## 3. Capture: one structured before-and-after record per reviewed draft

`feedback_records` table (adjust names to the codebase):

- **Links:** `draft_id`, `company_id`, `contact_id`, `run_id`
- **Before (immutable):** `raw_subject`, `raw_body`, exactly as generated. **Never update these.** Enforce it in the database (e.g. a trigger or no update path) and in code.
- **After:** `final_subject`, `final_body` (null when rejected)
- **Action:** `approved` / `edited` / `rejected`
- **Why (from the reviewer, required on edit/reject):** `reason` (one of the chips), `note` (free text, at least 5 words)
- **Is the signal meaningful? (class DP5: signal-meaningfulness)** Add a reason chip **"typo / formatting only"**. Such edits, and edits changing under 3% of scored words with no change to meaning, are marked `cosmetic = true`. Cosmetic edits still count in the disagreement score, but they get **no lesson** and are **never retrieved**, so noise doesn't teach the drafter. (Gemini can suggest `cosmetic` during lesson generation; the reviewer's chip always wins.)
- **What changed, in the class's terms:** tag each changed sentence by what it is: **hook** (opener), **bridge**, **angle/value**, **proof**, **CTA** (the ask). Gemini also labels the overall change: hook changed / angle changed / CTA changed / tone / length / facts corrected / recipient changed.
- **Lesson (inferred):** `lesson` (one line, written by Gemini from the before/after + reason + note), `lesson_source` = `inferred`, `lesson_edited_by` (null unless our team corrects it)
- **Diff:** a word-level diff (stored as JSON: inserted / deleted / unchanged runs), `words_changed_share` (0–1), and `disagreement_score` (0 / share × 100 / 100)
  - **Score only what the AI wrote.** Exclude the lines code inserts word for word (the ask, sender line, opt-out) from the diff share, so fixing the sender's name doesn't count as disagreeing with the AI. Subject + AI-written sentences together make up the text that's scored.
  - Define the share precisely, and put the formula in DECISIONS.md: (words deleted + words inserted) ÷ (scored words in raw + scored words in final), capped at 1.
- **Sentence-level changes:** for each Phase 2 `draft_sentences` row: `unchanged` / `edited` / `deleted`, plus any `added` sentences. Store this as `sentence_changes` (JSON: sentence id, role, source types, change type). This is what lets the feedback loop say things like "openers from company news get rewritten most".
- **Context for later matching** (copy from the Phase 2 draft and trace at review time; don't recompute): contact level, company stage, B2B description, `signal_id`, `angle`, `value_point_id`, `proof_point_id`, personalisation type (personal hook vs company news vs `evidence_only`), `research_fact_ids`, `evidence_ids`, `prompt_version`, `model`
- **Edit-check results:** which blocking checks failed and were fixed before sending, and any "new claim" warnings and whether the reviewer kept the line
- **For retrieval:** `embedding` (vector of the company description + raw draft + angle + note + lesson, from a Gemini embedding model), `search_text` (Postgres full-text `tsvector` over the same fields)
- **Reviewer:** `reviewer_id`, `reviewer_role` (client / team), `review_opened_at`, `review_submitted_at` (review time = the difference)
- **Delivery:** `intended_recipient` (real address, stored only), `sent_to` (always the test inbox), `provider_message_id`, `sent_at`, `send_status`
- **For outcome attribution later:**
  - **Our own `Message-ID` header** on every email, stored, plus a `reply_to` address we control, so a later phase can match an incoming reply to this exact email.
  - **A `variant` record** for the email: `prompt_version`, `angle`, `signal_id`, hook type (personal / company news / evidence_only), `value_point_id`, `proof_point_id`, stage framing, lessons used (ids, empty for now), and whether the reviewer edited it. A reply's intent can then be credited to the exact combination that produced the email.

Capture happens **in the same database transaction** as the status change, so a sent email always has a record. If capture fails, don't send.

## 4. Lesson generation (the "why" made reusable)

- Right after an edit or reject is saved, a background step (Phase 2's job pattern, or a short async call that can't hold up the reviewer's request) calls Gemini with: raw draft, final version (or "rejected"), the sentence changes with each sentence's role and sources, reason, note, contact level, company stage, angle.
- Ask for **one sentence, a rule someone could follow next time**, specific to the situation, e.g. "For Series A/B companies, don't claim enterprise scale; say 'larger companies'." Use structured output so you get exactly one string.
- The lesson must not contradict the reviewer's note. If Gemini's output fails a sanity check (empty, over ~40 words, or copies the whole email), store no lesson and flag the record for our team.
- Lesson generation failing must **not** block or undo the send. The record is saved first, the lesson is filled in after.
- Internal page: our team can read and correct lessons (`lesson_edited_by` records who).

## 5. Hybrid retrieval (built now, used for drafting next phase)

- Enable `pgvector` in our Postgres (confirm our provider supports it). Add a vector index on `embedding` and a GIN index on `search_text`.
- Compute the embedding and `search_text` when the lesson is saved.
- `findSimilarCorrections(newDraftContext, k = 3)`:
  1. **Filter:** same `contact_level`, `action` in (edited, rejected), last 90 days, has a lesson. Boost (don't require) matches on the same `angle`.
  2. **Meaning:** top 20 by cosine similarity of embeddings (query = new company description + new raw draft).
  3. **Exact words:** top 20 by Postgres full-text rank on the same query text.
  4. **Merge** with Reciprocal Rank Fusion (score = sum of 1 / (60 + rank) across both lists).
  5. Drop results below a minimum similarity (configurable). Return the top k **lessons**, not full emails.
- Make `k`, the 90 days, the minimum similarity and the fusion constant configurable.
- Tests with a small fixture set: a near-duplicate case ranks first; a different contact level is never returned; a record over 90 days old is excluded.
- **Is retrieval relevant? (class DP4: retrieve-relevance)**
  - "Similar" means the same ICP segment: contact level is a hard filter; same stage and same angle are boosts.
  - In the debug view, our team can mark each retrieved lesson **relevant / not relevant** for a draft, stored as `retrieval_judgments`.
  - Report a simple precision number: the share of retrieved lessons judged relevant, per week.
  - Log what was retrieved for every draft, so when Apply is switched on we can check whether drafts that used lessons got edited less.
- Do **not** change the drafting prompt in this phase (unless open decision 8 says otherwise). Add an internal debug view: pick a draft and see which lessons retrieval would return and why (both ranks shown).

Show the diff on the draft once reviewed (deleted words struck through, inserted words highlighted), so a reviewer or our team can see exactly what changed.

## Evals: DP4 and DP5 (keep `docs/EVALS.md` up to date)

DP4 and DP5 are the class's decision points where **evals are built**. Everything done at these two points must be measurable, logged and written up in `docs/EVALS.md`: what's measured, how, the data it needs, the current number, and what's still missing. Started from the attached `EVALS.md`.

- **DP5, signal-meaningfulness: is this edit a real signal or noise?** Log every cosmetic decision (reviewer chip or Gemini suggestion), the share of words changed, and the change labels. Build a way for our team to mark a sample of edits meaningful or noise, so we can measure how often the cosmetic rule agrees with a human.
- **DP4, retrieve-relevance: are the retrieved lessons relevant to this draft?** Log every retrieval (query, candidates, both rankings, final top k, scores). Store our team's relevant / not relevant judgments. Report the share judged relevant per week.

## Rules (fixed; never come from past records)

1. No email reaches a real contact in Phase 3. Test inbox only, enforced by the recipient rewrite, the final guard, and the kill switch.
2. Nothing sends without an explicit approve or edit by a signed-in reviewer.
3. The raw draft is never changed after it's generated.
4. Every send has a capture record; no record, no send.
5. One send per draft.
9. The sent email contains nothing that marks it as a test. Isolation is enforced by where it's sent (the allowlisted test inbox), never by changing its content.
8. Data protection: feedback records hold personal data (names, emails, notes). If the repo is public, logs and fixtures hold IDs only, and test fixtures use fake people.
6. Every edit and reject has a reason and a written note.
7. Lessons never override these rules.

## Engineering requirements

- **Tests:**
  - The sent email (subject, body, headers) contains no test markers and matches the approved or edited text exactly.
  - No code path can send to an address other than the current test inbox (try drafts with real addresses, CC fields, no test inbox set).
  - The dashboard refuses a test inbox that isn't on the allowlist. The app refuses to start with a public email domain on the allowlist. The final guard throws if the allowlist changes and the saved address is no longer on it. Client users get 403 on the setting.
  - Raw draft fields can't be updated.
  - Score calculation (untouched = 0, fully rewritten ≈ 100, rejected = 100).
  - Word-level diff on a few known pairs.
  - Two simultaneous reviews of one draft → one send.
  - Removing the opt-out line or adding a banned phrase blocks the send; a new untraced claim shows a warning.
  - Editing only the sender line scores 0.
  - A recipient change never sends anywhere but the test inbox; a different-person change blocks sending until the greeting matches; recipient changes aren't in the text score.
  - Cosmetic edits get no lesson and are never retrieved.
  - Sentence-change mapping on known edits (one sentence rewritten, one deleted, one added).
  - A failed capture blocks the send.
- Do one real end-to-end run: generate drafts for 2–3 contacts, approve one, edit one, reject one, and show me the test inbox and the three `feedback_records` rows.
- Update the README (new env vars: `TEST_INBOX_ADDRESS`, `SENDING_ENABLED`, the provider key).

## Open decisions (present options, I decide)

1. **Email provider:** the test inbox is decided, a real inbox: `inbox@example.test`, changeable from the dashboard within the allowlist. Still open: which sending provider (free tier only), and what it needs to deliver there reliably (e.g. a verified sending domain, SPF/DKIM) without landing in spam. Tell me in the plan.
2. **Embedding model and vector size:** which Gemini embedding model to use, and its vector size (affects storage and the index).
3. **Who reviews:** Sprinto (client role), our team, or both with the role logged on each record.
4. **Edit measure:** word-level (default above) vs character-level share changed.
5. **Redrafting after a reject:** Phase 2 allows one draft per contact. After a reject, should a reviewer be able to request a new draft (a new locked draft linked to the rejected one), or does the contact stay rejected?
6. **Kind of case for the weekly score later:** contact level (as planned) vs angle vs both. This changes what capture must index now.
7. **Recipient changes:** allow both "same person, new address" and "different person" (default above), or address only.
8. **Apply now or next phase.** Apply takes lessons from edits now and from outcomes later. The choice is about the edits half: switch on retrieved lessons in the drafting prompt now (closes the full loop, but on very little data) vs next phase (after enough reviewed drafts and retrieval-relevance checks). If now: put it behind a flag (`APPLY_LESSONS=false` by default) and record on each draft whether lessons were used.
9. Anything else that's ambiguous. **Ask, don't assume.**
