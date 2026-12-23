import type { Metadata } from "next";
import { liveSnapshot } from "@/lib/live/snapshot";
import type { LiveSnapshot } from "@/lib/live/types";
import { LiveBoard } from "./board";

// Public and read-only: no login (see src/proxy.ts). The board polls /api/live every 3 seconds.
export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Sprinto · Outreach to Meeting, live" };

export default async function LivePage() {
  let first: LiveSnapshot | null = null;
  try {
    first = await liveSnapshot();
  } catch (e) {
    console.error("live_first_render_failed", (e as Error).name);
  }
  return <LiveBoard first={first} />;
}
