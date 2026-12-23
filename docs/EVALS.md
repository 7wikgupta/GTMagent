# Evals: Sprinto Lead Discovery

The class's feedback loop has **decision points (DPs)** where we build evals. This file records, for each one: what we built there, what it measures, the data it needs, the current number, and what's still missing.
Update it whenever something at a DP changes.

---

## Phase 4: reply agent (DP6, DP7, Booking cluster)
Cases: `evals/cases/*.yaml`, from `docs/EVAL_CASES.md`. Run: `uv run python -m pipeline evals`. Full results: `docs/eval_report.md`.

| Area | Built | Pass | Fail | Critical failures | Not built yet | Last run |
|---|---|---|---|---|---|---|
| DP6 Reply branch | 13 / 13 | 13 | 0 | 0 | – | 23 Dec, 13:45 IST, real Gemini + judge |
| DP7 Scheduling | 10 / 10 | 10 | 0 | 0 | – | 23 Dec, 13:45 IST, fake calendar |
| Booking cluster (8) | 13 / 13 | 13 | 0 | 0 | – | 23 Dec, 13:45 IST, fake calendar |
| DP1 Shortlist | – | – | – | – | pending | – |
| DP2–DP5 | – | – | – | – | pending (run if time allows) | – |

7.6 passes since D97 (prospects abroad can book until 21:00 IST). 8.13 (Gemini timeout) was added 23 Dec.

## DP5. Signal-meaningfulness: is a reviewer's edit a real signal or noise?

**Where it is in the loop:** Signal, between the draft and the edited, sent email.

**What we built (Phase 3):**
- A required reason and a note (at least 5 words) on every edit and reject. Recipient changes need one too.
- A "typo / formatting only" reason chip. Edits with that reason, or that change under 3% of scored words with no change in meaning, are marked `cosmetic = true`.
- Cosmetic edits count in the disagreement score, but get **no lesson** and are **never retrieved**.
- Only the AI's own words are scored. The ask, sender line and opt-out are inserted by code and excluded.
- Recipient changes are counted separately from the text score.
- Every changed sentence is tagged hook / bridge / angle / proof / CTA, with an overall change label (hook changed, angle changed, CTA changed, tone, length, facts corrected, recipient changed).

**Evals to build:**
| Eval | Question | Metric | Data needed | Status |
|---|---|---|---|---|
| Cosmetic rule accuracy | Does `cosmetic` match a human's judgment? | Agreement (%) between the rule and our team's meaningful/noise labels on a sample | A labelled sample of edits (start with 30–50) | Built: **Lessons** page, meaningful/noise buttons, agreement shown. Gemini's own cosmetic view is stored too |
| Change-label accuracy | Are Gemini's change labels correct? | Share of labels our team agrees with | The same labelled sample | Built: "labels right?" yes/no on **Lessons** |
| Lesson quality | Does each lesson faithfully reflect the edit, reason and note? | Share of lessons our team accepts without editing (`lesson_edited_by` is empty) | Lessons + team corrections | Built: "lessons accepted as written" on **Lessons**; flagged lessons counted |
| Note quality | Are notes explaining *why*, not just "fixed"? | Share of notes that state a reason (team spot-check) | A sample of notes | To build |

**Known risk:** compulsory notes may push reviewers to approve untouched. Watch the untouched-approval rate and median review time. Both are on **Lessons**. Review time runs from when the page was opened (`review_opens`) to when the review was submitted.

**Current numbers:** none yet. No real draft has been reviewed: the live migration and deploy are waiting for approval. Tested only on fake data.

---

## DP4. Retrieve-relevance: are the retrieved past lessons relevant to this draft?

**Where it is in the loop:** Retrieve, fetching relevant past examples for this ICP.

**What we built (Phase 3):**
- Hybrid retrieval: Gemini embeddings (pgvector) plus Postgres full-text, merged with Reciprocal Rank Fusion.
- Hard filters: same contact level, edited or rejected, last 90 days, has a lesson, not cosmetic. Boosts: same stage, same angle.
- Up to k = 3 lessons, with a minimum similarity. k, the window, the minimum similarity and the fusion constant are configurable.
- Every retrieval is logged: query, candidates, both rankings, top k, scores.
- A debug view where our team marks each retrieved lesson relevant or not relevant (`retrieval_judgments`).

**Evals to build:**
| Eval | Question | Metric | Data needed | Status |
|---|---|---|---|---|
| Precision at k | Of the lessons retrieved, how many are relevant? | Relevant ÷ retrieved, per week | Team judgments in the debug view | Built: **Retrieval** page shows the log, judge buttons and weekly precision |
| Hybrid vs single method | Does hybrid beat embeddings-only or keywords-only? | Precision at k for each method on the same judged set | The judged set, re-ranked three ways | Data ready: each log stores both ranks per candidate. Comparison to build |
| Settings sweep | Which k, minimum similarity and boosts work best? | Precision at k across settings | The judged set | To build |
| Downstream effect (needs Apply) | Do drafts that used lessons get edited less? | Disagreement score with lessons vs without (Apply switch on/off) | Apply behind a switch + reviewed drafts | Waiting on Apply |

**Current numbers:** none yet (no lessons in the live database). Note: with under ~100 records in the first month, early numbers will be unreliable.

---

## Outcome loop (next phase): needed for evals later

Not a DP yet, but Phase 3 captures what it will need:
- a stored `Message-ID` (`email_sends.message_id`) and a `reply_to` address we control, so replies can be matched to the email that triggered them
- a `variant` record per sent email (prompt version, angle, signal, hook type, value point, proof point, stage framing, lessons used, edited or not)

Future evals:
- reply-intent classification accuracy
- reply and positive-reply rate by variant
- meetings booked by variant
