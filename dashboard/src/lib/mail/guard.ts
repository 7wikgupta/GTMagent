// The final check right before the provider call (D54). Every send path goes through assertSafeSend.
import { isAllowed, type Allowlist } from "./allowlist.ts";

export type Outgoing = {
  from: { name: string; address: string };
  to: { name: string; address: string }[];
  cc?: unknown;
  bcc?: unknown;
  replyTo: string;
  subject: string;
  text: string;
  messageId: string;
  envelope: { from: string; to: string[] };
  headers?: Record<string, string>;
};

export class SendBlocked extends Error {}

export function assertSafeSend(m: Outgoing, ctx: { inbox: string | null; allowlist: Allowlist; enabled: boolean }): void {
  if (!ctx.enabled) throw new SendBlocked("Sending is turned off (SENDING_ENABLED isn't true).");
  const inbox = (ctx.inbox ?? "").trim().toLowerCase();
  if (!inbox) throw new SendBlocked("No test inbox is set, so nothing can be sent.");
  if (!isAllowed(inbox, ctx.allowlist)) throw new SendBlocked("The test inbox is no longer on the allowlist.");
  const extra = (v: unknown) => v != null && (!Array.isArray(v) || v.length > 0) && v !== "";
  if (extra(m.cc) || extra(m.bcc)) throw new SendBlocked("CC and BCC are never allowed.");
  if (m.to.length !== 1 || m.to[0].address.trim().toLowerCase() !== inbox) {
    throw new SendBlocked("The email must go to the test inbox, and only to it.");
  }
  if (m.envelope.to.length !== 1 || m.envelope.to[0].trim().toLowerCase() !== inbox) {
    throw new SendBlocked("The delivery address must be the test inbox, and only it.");
  }
  if (m.headers && Object.keys(m.headers).length) throw new SendBlocked("No custom headers may be added.");
}
