// Runs once when the server starts. A public email domain on TEST_INBOX_ALLOWLIST stops the app (D60).
export async function register() {
  if (process.env.NEXT_RUNTIME !== "nodejs") return;
  const { parseAllowlist } = await import("./lib/mail/allowlist.ts");
  parseAllowlist(process.env.TEST_INBOX_ALLOWLIST);
}
