// Masking for the public /live page. Pure functions, unit-tested.

/** "priya@acme.com" → "p***@acme.com". Anything that isn't an email becomes "***". */
export function maskEmail(email: string | null | undefined): string {
  const m = /^\s*([^@\s]+)@([^@\s]+)\s*$/.exec(email ?? "");
  return m ? `${m[1][0]}***@${m[2].toLowerCase()}` : "***";
}

/** Masks every email address inside free text (message bodies, reasons, quotes). */
export function maskEmailsIn(text: string | null | undefined): string {
  return (text ?? "").replace(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, (e) => maskEmail(e));
}

/** Only plain http(s) links reach the page. */
export function safeUrl(u: unknown): string | null {
  if (typeof u !== "string") return null;
  try {
    const url = new URL(u);
    return url.protocol === "https:" || url.protocol === "http:" ? url.toString() : null;
  } catch {
    return null;
  }
}
