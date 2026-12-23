// Phase 3 against a real (embedded) Postgres with every migration: review, capture, sending and retries.
// Needs uv and the pipeline's Python environment; skipped where they aren't available.
import { after, before, beforeEach, test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import postgres from "postgres";
import type { Outgoing } from "../src/lib/mail/guard.ts";
import { changeTestInbox, retrySend, sendBlocker, submitReview, type Deps, type Submit } from "../src/lib/review/service.ts";
import { ADA, BODY, FIXED, SENTENCES, SUBJECT, VALUE } from "./fixtures.ts";

const helper = fileURLToPath(new URL("./db/pg.py", import.meta.url));
const pipeline = fileURLToPath(new URL("../../pipeline", import.meta.url));
const started = spawnSync("uv", ["run", "--project", pipeline, "python", helper, "start"], { encoding: "utf8" });
const pg = started.status === 0 ? JSON.parse(started.stdout.trim().split("\n").pop()!) : null;
const skip = pg ? false : "embedded Postgres unavailable";

let sql: postgres.Sql;
const INBOX = "inbox@sim.test";
const ENV = { TEST_INBOX_ADDRESS: INBOX, TEST_INBOX_ALLOWLIST: INBOX, SENDING_ENABLED: "true", SENDER_SMTP_USER: "sender@ours.test",
  SENDER_SMTP_APP_PASSWORD: "unused" };

type Box = { sent: Outgoing[]; fail: number; lessons: string[]; alerts: string[][] };
let box: Box;

function deps(env: Record<string, string | undefined> = ENV): Deps {
  return {
    sql, env, fixed: FIXED,
    mailer: { send: async (m) => {
      if (box.fail > 0) { box.fail--; throw new Error("SMTP down"); }
      box.sent.push(m);
      return { messageId: m.messageId, response: "250 OK" };
    } },
    dispatchLesson: async (id) => { box.lessons.push(id); },
    alert: async (title, lines) => { box.alerts.push([title, ...lines]); },
  };
}

before(async () => {
  if (!pg) return;
  const sock = readdirSync(pg.socket).find((f: string) => f.startsWith(".s.PGSQL.") && !f.endsWith(".lock"))!;
  sql = postgres({ path: `${pg.socket}/${sock}`, database: pg.db, username: "postgres", prepare: false, onnotice: () => {} });
});
after(async () => {
  if (!pg) return;
  await sql.end();
  spawnSync("uv", ["run", "--project", pipeline, "python", helper, "stop", pg.dir]);
});
beforeEach(() => { box = { sent: [], fail: 0, lessons: [], alerts: [] }; });

let n = 0;
async function seed() {
  n++;
  const [org] = await sql`insert into organizations (slug, name) values (${`o${n}`}, 'Org') returning id`;
  const [team] = await sql`insert into users (email, name, role, org_id) values (${`rev${n}@ours.test`}, ${`Reviewer ${n}`}, 'team', ${org.id}) returning id, email, name, role`;
  const [client] = await sql`insert into users (email, name, role, org_id) values (${`cli${n}@client.test`}, ${`Client ${n}`}, 'client', ${org.id}) returning id, email, name, role`;
  const [co] = await sql`insert into companies (name, domain, status) values ('Beta Ops', ${`beta-ops${n}.test`}, 'qualified') returning id`;
  const [k] = await sql`insert into contacts (company_id, first_name, last_name, position, email, match_type)
                        values (${co.id}, 'Ada', 'Example', 'CTO', ${ADA.email}, 'hierarchy') returning id`;
  const [j] = await sql`insert into draft_jobs (contact_id, company_id, requested_by, state) values (${k.id}, ${co.id}, 'me', 'pending') returning id`;
  const [d] = await sql`
    insert into drafts (job_id, contact_id, company_id, subject, body, word_count, sign_off, angle, stage, contact_level,
      value_point_id, personalisation, personalisation_hook, claims_used, prompt_version, model)
    values (${j.id}, ${k.id}, ${co.id}, ${SUBJECT}, ${BODY}, 60, ${FIXED.senderLine}, 'unblock_deals', 'series_a', 'cto',
      'unblock_deals', 'company', '{}', '[]', 'draft-v1', 'fake-model') returning id`;
  for (const s of SENTENCES) {
    await sql`insert into draft_sentences (draft_id, position, text, role, sources, why)
              values (${d.id}, ${s.position}, ${s.text}, ${s.role}, ${sql.json(s.sources)}, 'why')`;
  }
  return { draft: d.id as string, contact: k.id as string, team: team as never, client: client as never };
}

const approve: Submit = { decision: "send", subject: SUBJECT, body: BODY, recipient: ADA };
const one = async (q: postgres.PendingQuery<postgres.Row[]>) => (await q)[0];

test("approving untouched sends exactly the draft to the test inbox, addressed by name", { skip }, async () => {
  const s = await seed();
  const r = await submitReview(deps(), s.draft, s.team, approve);
  assert.ok(r.ok && r.status === "sent_approved" && r.score === 0 && r.delivery?.state === "sent", JSON.stringify(r));
  assert.equal(box.sent.length, 1);
  const m = box.sent[0];
  assert.deepEqual([m.to, m.envelope.to, m.subject, m.text], [[{ name: "Ada Example", address: INBOX }], [INBOX], SUBJECT, BODY]);
  assert.equal(m.cc, undefined);
  const f = await one(sql`select * from feedback_records_v where draft_id = ${s.draft}`);
  assert.deepEqual([f.action, Number(f.disagreement_score), f.lesson_status, f.reviewer_role, f.raw_body], ["approved", 0, "none", "team", BODY]);
  const e = await one(sql`select * from email_sends where draft_id = ${s.draft}`);
  assert.deepEqual([e.state, e.intended_recipient, e.sent_to, e.message_id], ["sent", ADA.email, INBOX, m.messageId]);
  const v = await one(sql`select * from email_variants where draft_id = ${s.draft}`);
  assert.deepEqual([v.angle, v.hook_type, v.edited, v.lessons_used], ["unblock_deals", "company", false, []]);
  assert.deepEqual(box.lessons, []);
});

test("an edit is re-checked, scored, captured, and its lesson job started", { skip }, async () => {
  const s = await seed();
  const body = BODY.replace(VALUE, "Sprinto keeps SOC 2 evidence current, so your team spends less time on audits.");
  const noWhy = await submitReview(deps(), s.draft, s.client, { ...approve, body });
  assert.ok(!noWhy.ok && noWhy.status === 422);
  const short = await submitReview(deps(), s.draft, s.client, { ...approve, body, reason: "too_generic", note: "fixed" });
  assert.ok(!short.ok && /Say why/.test(short.error));
  const r = await submitReview(deps(), s.draft, s.client, { ...approve, body, reason: "too_generic",
    note: "The value line read like a brochure, not a person.", blockingSeen: ["length"] });
  assert.ok(r.ok && r.status === "sent_edited" && r.score > 0 && r.score < 100, JSON.stringify(r));
  const f = await one(sql`select * from feedback_records where draft_id = ${s.draft}`);
  assert.deepEqual([f.action, f.reviewer_role, f.lesson_status, f.recipient_change], ["edited", "client", "pending", "none"]);
  assert.ok(f.sentence_changes.some((c: { role: string; change: string }) => c.role === "value" && c.change !== "unchanged"));
  assert.deepEqual(f.edit_checks.blocking_fixed, ["length"]);
  assert.deepEqual(box.lessons, [f.id]);
  assert.equal(box.sent[0].text, body);
});

test("a blocking problem stops the send and records nothing", { skip }, async () => {
  const s = await seed();
  const r = await submitReview(deps(), s.draft, s.team, { ...approve, body: BODY.replace(`\n\n${FIXED.optOut}`, ""),
    reason: "too_long", note: "Removed the last line because it felt long." });
  assert.ok(!r.ok && r.status === 422 && r.checks?.some((c) => c.id === "opt_out" && !c.ok));
  assert.equal(box.sent.length, 0);
  assert.equal((await one(sql`select status from drafts where id = ${s.draft}`)).status, "pending");
  assert.equal((await one(sql`select count(*)::int as n from feedback_records where draft_id = ${s.draft}`)).n, 0);
});

test("a reject needs a reason and a note, and sends nothing", { skip }, async () => {
  const s = await seed();
  const rej: Submit = { ...approve, decision: "reject" };
  assert.ok(!(await submitReview(deps(), s.draft, s.team, rej)).ok);
  const r = await submitReview(deps(), s.draft, s.team, { ...rej, reason: "wrong_angle", note: "This company sells to consumers, not enterprises." });
  assert.ok(r.ok && r.status === "rejected" && r.score === 100);
  const f = await one(sql`select * from feedback_records where draft_id = ${s.draft}`);
  assert.deepEqual([f.final_body, f.action, f.lesson_status], [null, "rejected", "pending"]);
  assert.equal(box.sent.length, 0);
});

test("two reviewers at once: one send, and the second is told who reviewed it", { skip }, async () => {
  const s = await seed();
  const [a, b] = await Promise.all([submitReview(deps(), s.draft, s.team, approve), submitReview(deps(), s.draft, s.client, approve)]);
  const fail = [a, b].find((x) => !x.ok) as { error: string } | undefined;
  assert.equal([a, b].filter((x) => x.ok).length, 1);
  assert.match(fail!.error, /^Already reviewed by (Reviewer|Client) \d+\.$/);
  assert.equal(box.sent.length, 1);
  assert.equal((await one(sql`select count(*)::int as n from email_sends where draft_id = ${s.draft}`)).n, 1);
});

test("no test inbox, a bad allowlist or the kill switch: refused before anything is recorded", { skip }, async () => {
  const s = await seed();
  for (const env of [{ ...ENV, TEST_INBOX_ADDRESS: "" }, { ...ENV, TEST_INBOX_ALLOWLIST: "other@sim.test" },
                     { ...ENV, SENDING_ENABLED: "false" }, { ...ENV, SENDER_SMTP_USER: "" }]) {
    const r = await submitReview(deps(env), s.draft, s.team, approve);
    assert.ok(!r.ok && r.status === 409, JSON.stringify(r));
  }
  assert.equal(box.sent.length, 0);
  assert.equal((await one(sql`select status from drafts where id = ${s.draft}`)).status, "pending");
});

test("a different person: blocked until the greeting matches; still only the test inbox", { skip }, async () => {
  const s = await seed();
  const grace = { name: "Grace Hopper", role: "Head of Security", email: "grace@elsewhere.test" };
  const why = { reason: "wrong_person" as const, note: "The CTO isn't the buyer here; security is." };
  const blocked = await submitReview(deps(), s.draft, s.team, { ...approve, recipient: grace, ...why });
  assert.ok(!blocked.ok && blocked.checks?.some((c) => c.id === "name" && !c.ok));
  const r = await submitReview(deps(), s.draft, s.team, { ...approve, body: BODY.replace("Hi Ada,", "Hi Grace,"), recipient: grace, ...why });
  assert.ok(r.ok && r.score === 0, JSON.stringify(r));
  assert.deepEqual(box.sent[0].to, [{ name: "Grace Hopper", address: INBOX }]);
  const f = await one(sql`select * from feedback_records where draft_id = ${s.draft}`);
  assert.deepEqual([f.recipient_change, f.final_recipient.email, f.original_recipient.email], ["different_person", grace.email, ADA.email]);
  assert.equal((await one(sql`select intended_recipient from email_sends where draft_id = ${s.draft}`)).intended_recipient, grace.email);
  assert.equal((await one(sql`select email from contacts where id = ${s.contact}`)).email, ADA.email);   // Hunter's stays
});

test("a failed capture blocks the send", { skip }, async () => {
  const s = await seed();
  await sql`create or replace function boom() returns trigger language plpgsql as $$ begin raise exception 'capture failed'; end $$`;
  await sql`create trigger boom before insert on email_variants for each row execute function boom()`;
  try {
    await assert.rejects(submitReview(deps(), s.draft, s.team, approve), /capture failed/);
  } finally {
    await sql`drop trigger boom on email_variants`;
  }
  assert.equal(box.sent.length, 0);
  assert.equal((await one(sql`select status from drafts where id = ${s.draft}`)).status, "pending");
  assert.equal((await one(sql`select count(*)::int as n from feedback_records where draft_id = ${s.draft}`)).n, 0);
});

test("a provider error marks send_failed; a retry sends once with the same Message-ID", { skip }, async () => {
  const s = await seed();
  box.fail = 1;
  const r = await submitReview(deps(), s.draft, s.team, approve);
  assert.ok(r.ok && r.delivery?.state === "failed");
  assert.equal((await one(sql`select status from drafts where id = ${s.draft}`)).status, "send_failed");
  const id = (await one(sql`select message_id from email_sends where draft_id = ${s.draft}`)).message_id;
  const again = await retrySend(deps(), s.draft, s.team);
  assert.ok(again.ok && again.delivery.state === "sent");
  assert.equal(box.sent.length, 1);
  assert.equal(box.sent[0].messageId, id);
  assert.equal((await one(sql`select status from drafts where id = ${s.draft}`)).status, "sent_approved");
  assert.ok(!(await retrySend(deps(), s.draft, s.team)).ok);    // never a second send
});

test("a cosmetic chip gets no lesson job", { skip }, async () => {
  const s = await seed();
  const r = await submitReview(deps(), s.draft, s.team, { ...approve, subject: "Security reviews after Series A.",
    reason: "typo_formatting", note: "Added a full stop to the subject line." });
  assert.ok(r.ok);
  const f = await one(sql`select cosmetic, cosmetic_source, lesson_status from feedback_records where draft_id = ${s.draft}`);
  assert.deepEqual([f.cosmetic, f.cosmetic_source, f.lesson_status], [true, "reviewer", "none"]);
  assert.deepEqual(box.lessons, []);
});

test("the test inbox can only change to an allowlisted address; changes are logged and announced", { skip }, async () => {
  const s = await seed();
  const env = { ...ENV, TEST_INBOX_ALLOWLIST: `${INBOX}, @sim2.test` };
  const bad = await changeTestInbox(deps(env), s.team, "someone@gmail.com");
  assert.ok(!bad.ok && /Not an approved test address/.test(bad.error));
  const ok = await changeTestInbox(deps(env), s.team, "Agent@sim2.test");
  assert.ok(ok.ok && ok.address === "agent@sim2.test");
  const log = await one(sql`select * from test_inbox_changes order by id desc limit 1`);
  assert.deepEqual([log.old_address, log.new_address], [INBOX, "agent@sim2.test"]);
  assert.match(box.alerts[0].join(" "), /agent@sim2\.test/);
  // The saved address falls off the allowlist: nothing can be sent until it's fixed.
  assert.match((await sendBlocker(deps(ENV)))!, /isn't on the allowlist/);
  await sql`delete from app_settings where key = 'test_inbox'`;
});
