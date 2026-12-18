import "server-only";
import { createHmac, timingSafeEqual } from "node:crypto";
import { cookies } from "next/headers";

// D28: the Fetcher comparison page needs the team role AND its own password.
// After the password is entered we set a signed, httpOnly cookie bound to the user.
const COOKIE = "cmp_gate";
const TTL_MS = 12 * 60 * 60 * 1000;

function secret(): string {
  const s = process.env.COMPARISON_PASSWORD;
  if (!s) throw new Error("COMPARISON_PASSWORD is not set");
  return s;
}

function sign(userId: string, exp: number): string {
  return createHmac("sha256", secret()).update(`${userId}.${exp}`).digest("hex");
}

export function passwordMatches(input: string): boolean {
  const a = Buffer.from(input);
  const b = Buffer.from(secret());
  return a.length === b.length && timingSafeEqual(a, b);
}

export async function grant(userId: string) {
  const exp = Date.now() + TTL_MS;
  (await cookies()).set(COOKIE, `${exp}.${sign(userId, exp)}`, {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "strict",
    path: "/",
    maxAge: TTL_MS / 1000,
  });
}

export async function isUnlocked(userId: string): Promise<boolean> {
  if (!process.env.COMPARISON_PASSWORD) return false;
  const v = (await cookies()).get(COOKIE)?.value;
  if (!v) return false;
  const [expS, sig] = v.split(".");
  const exp = Number(expS);
  if (!exp || exp < Date.now() || !sig) return false;
  const want = Buffer.from(sign(userId, exp));
  const got = Buffer.from(sig);
  return want.length === got.length && timingSafeEqual(want, got);
}
