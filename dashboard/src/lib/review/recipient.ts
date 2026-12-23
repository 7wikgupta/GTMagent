// Changing who the email is for (D68). Hunter's contact stays unchanged; the reviewer's version is captured.

export type Recipient = { name: string; role: string | null; email: string };
export type RecipientChange = "none" | "address_only" | "different_person";

const EMAIL = /^[^\s@<>(),;:"]+@[a-z0-9-]+(\.[a-z0-9-]+)+$/i;

export const firstName = (name: string) => name.trim().split(/\s+/)[0] ?? "";
export const validEmail = (a: string) => a.length <= 254 && EMAIL.test(a.trim());

export function classify(original: Recipient, final: Recipient): RecipientChange {
  const n = (s: string | null) => (s ?? "").trim().toLowerCase().replace(/\s+/g, " ");
  if (n(original.name) !== n(final.name) || n(original.role) !== n(final.role)) return "different_person";
  if (n(original.email) !== n(final.email)) return "address_only";
  return "none";
}

/** Problems that block sending, and a warning that doesn't. */
export function recipientProblems(final: Recipient, companyDomain: string): { block: string | null; warn: string | null } {
  if (!final.name.trim()) return { block: "Add the recipient's name.", warn: null };
  if (!validEmail(final.email)) return { block: "That email address isn't valid.", warn: null };
  const domain = final.email.trim().toLowerCase().split("@")[1];
  const d = companyDomain.toLowerCase();
  const warn = domain === d || domain.endsWith("." + d) ? null : `This address isn't at ${d}. Make sure it's the right person.`;
  return { block: null, warn };
}
