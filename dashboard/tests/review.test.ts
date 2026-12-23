// Phase 3 pure logic: diff and score, sentence mapping, the edit checks, recipients and notes.
import { test } from "node:test";
import assert from "node:assert/strict";
import { wordDiff, share } from "../src/lib/review/diff.ts";
import { capture } from "../src/lib/review/capture.ts";
import { editChecks } from "../src/lib/review/checks.ts";
import { noteProblem } from "../src/lib/review/reasons.ts";
import { classify, recipientProblems } from "../src/lib/review/recipient.ts";
import { segment, tokens } from "../src/lib/review/text.ts";
import { ADA, ASK, BODY, BRIDGE, FIXED, OPENER, SENTENCES, SUBJECT, VALUE } from "./fixtures.ts";

const raw = { subject: SUBJECT, body: BODY, sentences: SENTENCES };
const cap = (subject: string, body: string, to = ADA) => capture(raw, { subject, body }, false, ADA, to, FIXED);
const known = [SUBJECT, BODY, "Beta Ops", "beta-ops.test", ADA.name, ...SENTENCES.flatMap((s) => s.sources.map((x) => x.text))].join("\n");
const checks = (body: string, first = "Ada", subject = SUBJECT) => editChecks({ subject, body, firstName: first, fixed: FIXED, known });
const failed = (body: string, first = "Ada") => checks(body, first).blocking.filter((c) => !c.ok).map((c) => c.id);

test("word diff on known pairs", () => {
  const d = wordDiff(tokens("the quick brown fox"), tokens("the slow brown fox jumps"));
  assert.deepEqual(d.runs, [{ op: "equal", text: "the" }, { op: "delete", text: "quick" }, { op: "insert", text: "slow" },
    { op: "equal", text: "brown fox" }, { op: "insert", text: "jumps" }]);
  assert.equal(d.deleted, 1);
  assert.equal(d.inserted, 2);
  assert.equal(share(1, 2, 4, 5), 3 / 9);
  assert.equal(share(50, 50, 10, 10), 1);
});

test("the segmenter finds the lines code inserts", () => {
  const s = segment(BODY, FIXED);
  assert.equal(s.greetingName, "Ada");
  assert.equal(s.ask, ASK);
  assert.equal(s.sender, FIXED.senderLine);
  assert.deepEqual(s.scored, [`${OPENER} ${BRIDGE}`, VALUE]);
});

test("score: untouched = 0, fully rewritten ≈ 100, rejected = 100", () => {
  assert.deepEqual([cap(SUBJECT, BODY).action, cap(SUBJECT, BODY).score], ["approved", 0]);
  const rewritten = ["Hi Ada,", "Congrats on the news from your team this winter, truly exciting times.", "We help startups pass audits quickly.", ASK, FIXED.senderLine, FIXED.optOut].join("\n\n");
  const r = cap("Quick question", rewritten);
  assert.equal(r.action, "edited");
  assert.ok(r.score > 95, String(r.score));
  const rej = capture(raw, null, true, ADA, ADA, FIXED);
  assert.deepEqual([rej.action, rej.score, rej.share], ["rejected", 100, 1]);
});

test("editing only the sender line scores 0, and so does a recipient change", () => {
  const r = cap(SUBJECT, BODY.replace(FIXED.senderLine, `${FIXED.senderName} G., Growth Lead`));
  assert.deepEqual([r.action, r.score], ["edited", 0]);
  const moved = cap(SUBJECT, BODY, { ...ADA, email: "ada.e@beta-ops.test" });
  assert.deepEqual([moved.action, moved.score, moved.recipientChange], ["approved", 0, "address_only"]);
});

test("sentence changes: one rewritten, one deleted, one added", () => {
  const body = ["Hi Ada,", `Saw that Beta Ops raised a $12M Series A this December. Most teams your size get asked for SOC 2 by the first big customer.`,
    "Sprinto keeps evidence current automatically, so audits take less of your time.", ASK, FIXED.senderLine, FIXED.optOut].join("\n\n");
  const r = cap(SUBJECT, body);
  const by = (role: string | null) => r.sentenceChanges.filter((c) => c.role === role).map((c) => c.change);
  assert.deepEqual(by("opener"), ["edited"]);
  assert.deepEqual(by("bridge"), ["deleted"]);
  assert.deepEqual(by("ask"), ["unchanged"]);
  assert.ok(by(null).includes("added"));
  assert.deepEqual(r.sentenceChanges.find((c) => c.role === "opener")!.source_types, ["research_fact"]);
});

test("the untouched email passes every blocking check", () => {
  assert.deepEqual(failed(BODY), []);
  assert.deepEqual(checks(BODY).warnings, []);
});

test("removing or changing the opt-out line blocks the send", () => {
  assert.deepEqual(failed(BODY.replace(`\n\n${FIXED.optOut}`, "")), ["opt_out"]);
  assert.deepEqual(failed(BODY.replace(FIXED.optOut, FIXED.optOut.replace("no", "stop"))), ["opt_out"]);
});

test("a missing sender, a banned phrase, the wrong name and too many words block the send", () => {
  assert.ok(failed(BODY.replace(`${FIXED.senderLine}\n\n`, "")).includes("sender"));
  assert.deepEqual(failed(BODY.replace(VALUE, `${VALUE} It's a game-changer.`)), ["banned"]);
  assert.deepEqual(failed(BODY, "Grace"), ["name"]);
  assert.deepEqual(failed(BODY.replace(VALUE, `${VALUE} ${"More words here. ".repeat(40)}`)), ["length"]);
});

test("a new, untraced claim warns but doesn't block", () => {
  const body = BODY.replace(VALUE, `${VALUE} Acme Corp cut its audit time by 40% in March.`);
  const c = checks(body);
  assert.deepEqual(c.blocking.filter((x) => !x.ok), []);
  assert.equal(c.warnings.length, 1);
  assert.deepEqual(c.warnings[0].terms, ["Acme", "Corp", "40%", "March"]);
});

test("a different person: the greeting must use the new name", () => {
  const grace = { name: "Grace Hopper", role: "Head of Security", email: "grace@beta-ops.test" };
  assert.equal(classify(ADA, grace), "different_person");
  assert.deepEqual(failed(BODY, "Grace"), ["name"]);
  assert.deepEqual(failed(BODY.replace("Hi Ada,", "Hi Grace,"), "Grace"), []);
  assert.equal(recipientProblems(grace, "beta-ops.test").warn, null);
  assert.match(recipientProblems({ ...grace, email: "grace@gmail.com" }, "beta-ops.test").warn!, /isn't at beta-ops.test/);
  assert.ok(recipientProblems({ ...grace, email: "not-an-address" }, "beta-ops.test").block);
});

test("notes: at least 5 words that say why", () => {
  assert.ok(noteProblem("fixed"));
  assert.ok(noteProblem("ok ok ok ok ok"));
  assert.ok(noteProblem("changed it a bit"));
  assert.equal(noteProblem("The opener explained their own product back to them."), null);
});
