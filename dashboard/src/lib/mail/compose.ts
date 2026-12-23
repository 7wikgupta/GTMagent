// The email exactly as a real recipient would get it (D62): no banner, prefix, footer or custom header.
// `To` shows the intended person's name with the test inbox's address; their real address stays in our database.
import type { Outgoing } from "./guard.ts";

export type Sender = { name: string; address: string; replyTo: string };

export function senderFrom(env: Record<string, string | undefined>, senderLine: string): Sender | null {
  const address = env.SENDER_SMTP_USER?.trim();
  if (!address) return null;
  return { name: senderLine.split(",")[0].trim(), address, replyTo: env.REPLY_TO_ADDRESS?.trim() || address };
}

export function messageIdFor(id: string, sender: Sender) {
  return `<${id}@${sender.address.split("@")[1]}>`;
}

export function compose(o: { sender: Sender; toName: string; inbox: string; subject: string; body: string; messageId: string }): Outgoing {
  return {
    from: { name: o.sender.name, address: o.sender.address },
    to: [{ name: o.toName, address: o.inbox }],
    replyTo: o.sender.replyTo,
    subject: o.subject,
    text: o.body,
    messageId: o.messageId,
    envelope: { from: o.sender.address, to: [o.inbox] },
  };
}
