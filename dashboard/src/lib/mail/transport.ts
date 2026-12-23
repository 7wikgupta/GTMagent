// The provider call. Gmail SMTP as the sender's own Google Workspace mailbox (D63, D73), so SPF, DKIM and DMARC
// all pass for its domain. Nothing here decides who receives an email: assertSafeSend runs first, every time.
import nodemailer from "nodemailer";
import { assertSafeSend, type Outgoing } from "./guard.ts";
import type { Allowlist } from "./allowlist.ts";

export type Sent = { messageId: string; response: string };
export type Mailer = { send(m: Outgoing): Promise<Sent> };

type Transport = { sendMail(o: object): Promise<{ messageId: string; response?: unknown; message?: unknown }> };

/** Wraps any nodemailer transport. The message is passed as built: no headers are added (no X-Mailer either). */
export function nodemailerMailer(t: Transport): Mailer {
  return {
    async send(m) {
      const r = await t.sendMail({ ...m, xMailer: false, disableUrlAccess: true, disableFileAccess: true });
      return { messageId: r.messageId, response: String(r.response ?? r.message ?? "") };
    },
  };
}

export function smtpMailer(env: Record<string, string | undefined>): Mailer | null {
  const user = env.SENDER_SMTP_USER, pass = env.SENDER_SMTP_APP_PASSWORD;
  if (!user || !pass) return null;
  return nodemailerMailer(nodemailer.createTransport({
    host: "smtp.gmail.com", port: 465, secure: true, auth: { user, pass },
    connectionTimeout: 15_000, greetingTimeout: 15_000, socketTimeout: 30_000,
  }));
}

/** The only way to send: the guard, then the provider. */
export async function guardedSend(mailer: Mailer, m: Outgoing, ctx: { inbox: string | null; allowlist: Allowlist; enabled: boolean }) {
  assertSafeSend(m, ctx);
  return mailer.send(m);
}
