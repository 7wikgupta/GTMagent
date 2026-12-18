import { apiViewer } from "@/lib/auth";
import { isUnlocked } from "@/lib/comparison-gate";
import type { Viewer } from "@/lib/auth";

/** Team role + comparison password cookie (D28). */
export async function comparisonAccess(): Promise<{ viewer: Viewer } | { deny: Response }> {
  const a = await apiViewer(true);
  if ("deny" in a) return a;
  if (!(await isUnlocked(a.viewer.id))) return { deny: Response.json({ error: "Locked" }, { status: 403 }) };
  return a;
}
