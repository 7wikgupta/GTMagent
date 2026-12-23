// TEST_INBOX_ALLOWLIST (D60): exact addresses, or "@domain" for a domain we own. A public email domain can only
// ever be listed as exact addresses, or anyone with an account there could become the "test inbox".

export const PUBLIC_DOMAINS = new Set(["gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com",
  "yahoo.com", "ymail.com", "rocketmail.com", "icloud.com", "me.com", "mac.com", "aol.com", "proton.me", "protonmail.com",
  "pm.me", "gmx.com", "gmx.net", "gmx.de", "mail.com", "zoho.com", "zohomail.com", "yandex.com", "yandex.ru", "qq.com",
  "163.com", "126.com", "rediffmail.com", "hey.com", "fastmail.com", "tutanota.com", "tuta.io", "web.de", "mail.ru",
  "inbox.com", "outlook.in", "yahoo.co.in", "yahoo.co.uk", "hotmail.co.uk", "live.in"]);

export type Allowlist = { addresses: string[]; domains: string[] };

const ADDRESS = /^[^\s@<>(),;:"]+@[a-z0-9-]+(\.[a-z0-9-]+)+$/i;
const DOMAIN = /^@[a-z0-9-]+(\.[a-z0-9-]+)+$/i;

export class AllowlistError extends Error {}

/** Throws on any entry that isn't an address or "@domain", and on any public email domain. */
export function parseAllowlist(raw: string | undefined | null): Allowlist {
  const list: Allowlist = { addresses: [], domains: [] };
  for (const e of (raw ?? "").split(",").map((x) => x.trim().toLowerCase()).filter(Boolean)) {
    if (DOMAIN.test(e)) {
      const d = e.slice(1);
      if (PUBLIC_DOMAINS.has(d)) {
        throw new AllowlistError(`TEST_INBOX_ALLOWLIST: ${e} is a public email domain. List exact addresses instead.`);
      }
      list.domains.push(d);
    } else if (ADDRESS.test(e)) {
      list.addresses.push(e);
    } else {
      throw new AllowlistError(`TEST_INBOX_ALLOWLIST: “${e}” is neither an address nor “@domain”.`);
    }
  }
  return list;
}

export function isAllowed(address: string | null | undefined, list: Allowlist): boolean {
  const a = (address ?? "").trim().toLowerCase();
  if (!ADDRESS.test(a)) return false;
  return list.addresses.includes(a) || list.domains.includes(a.split("@")[1]);
}
