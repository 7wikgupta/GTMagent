// Phase 3 send path: the allowlist, the final guard, and the exact email that goes out.
import { test } from "node:test";
import assert from "node:assert/strict";
import nodemailer from "nodemailer";
import { AllowlistError, isAllowed, parseAllowlist } from "../src/lib/mail/allowlist.ts";
import { compose, messageIdFor, senderFrom } from "../src/lib/mail/compose.ts";
import { assertSafeSend, SendBlocked } from "../src/lib/mail/guard.ts";
import { guardedSend, nodemailerMailer } from "../src/lib/mail/transport.ts";
import { BODY, FIXED, SUBJECT } from "./fixtures.ts";

const INBOX = "inbox@sim.test";
const list = parseAllowlist(INBOX);
const sender = senderFrom({ SENDER_SMTP_USER: "sender@ours.test" }, FIXED.senderLine)!;
const msg = (over = {}) => ({ ...compose({ sender, toName: "Ada Example", inbox: INBOX, subject: SUBJECT, body: BODY,
  messageId: messageIdFor("11111111-1111-4111-8111-111111111111", sender) }), ...over });
const ctx = { inbox: INBOX, allowlist: list, enabled: true };

test("public email domains can only be exact addresses on the allowlist", () => {
  assert.throws(() => parseAllowlist("@gmail.com"), AllowlistError);
  assert.throws(() => parseAllowlist("someone@ours.test, @outlook.com"), AllowlistError);
  assert.throws(() => parseAllowlist("ours.test"), AllowlistError);
  const l = parseAllowlist("someone@gmail.com, @ours.test");
  assert.ok(isAllowed("someone@gmail.com", l));
  assert.ok(isAllowed("anyone@ours.test", l));
  assert.ok(!isAllowed("other@gmail.com", l));
  assert.ok(!isAllowed("x@sub.ours.test", l));
});

test("the guard only lets one email to the current, allowlisted test inbox through", () => {
  assert.doesNotThrow(() => assertSafeSend(msg(), ctx));
  const real = { name: "Ada Example", address: "ada@beta-ops.test" };
  for (const [why, m, c] of [
    ["real address", msg({ to: [real] }), ctx],
    ["extra recipient", msg({ to: [{ name: "Ada", address: INBOX }, real] }), ctx],
    ["cc", msg({ cc: "ada@beta-ops.test" }), ctx],
    ["bcc", msg({ bcc: ["ada@beta-ops.test"] }), ctx],
    ["envelope", msg({ envelope: { from: sender.address, to: [real.address] } }), ctx],
    ["custom header", msg({ headers: { "X-Intended-Recipient": real.address } }), ctx],
    ["no test inbox", msg(), { ...ctx, inbox: null }],
    ["allowlist changed since it was saved", msg(), { ...ctx, allowlist: parseAllowlist("someone@else.test") }],
    ["kill switch", msg(), { ...ctx, enabled: false }],
  ] as const) {
    assert.throws(() => assertSafeSend(m, c), SendBlocked, why);
  }
});

test("a blocked email never reaches the provider", async () => {
  let calls = 0;
  const mailer = { send: async () => { calls++; return { messageId: "x", response: "ok" }; } };
  await assert.rejects(guardedSend(mailer, msg({ to: [{ name: "Ada", address: "ada@beta-ops.test" }] }), ctx), SendBlocked);
  assert.equal(calls, 0);
});

const qp = (s: string) => s.replace(/=\r?\n/g, "").replace(/=([0-9A-F]{2})/g, (_, h) => String.fromCharCode(parseInt(h, 16)));

test("the email that arrives has no test markers and is exactly the approved text", async () => {
  // What our wrapper hands the provider, rendered by nodemailer exactly as SMTP would send it.
  let passed: object = {};
  await nodemailerMailer({ sendMail: async (o: object) => { passed = o; return { messageId: "x" }; } }).send(msg());
  const t = nodemailer.createTransport({ streamTransport: true, buffer: true, newline: "unix" });
  const raw = ((await t.sendMail(passed)) as unknown as { message: Buffer }).message.toString();
  const [head, ...rest] = raw.split("\n\n");
  const names = head.split("\n").filter((l) => /^\S/.test(l)).map((l) => l.split(":")[0].toLowerCase());
  assert.deepEqual(names.sort(), ["content-transfer-encoding", "content-type", "date", "from", "message-id", "mime-version", "reply-to", "subject", "to"]);
  assert.match(head, /^To: Ada Example <inbox@sim\.test>$/m);
  assert.match(head, /^From: Satwik <sender@ours\.test>$/m);
  assert.match(head, /^Reply-To: sender@ours\.test$/m);
  assert.match(head, /^Subject: Security reviews after Series A$/m);
  assert.match(head, /^Message-ID: <11111111-1111-4111-8111-111111111111@ours\.test>$/m);
  assert.doesNotMatch(raw, /\[TEST\]|intended for|x-intended|x-mailer/i);
  assert.equal(qp(rest.join("\n\n")).trim(), BODY);
  assert.ok(!raw.includes("ada@beta-ops.test"));
});
