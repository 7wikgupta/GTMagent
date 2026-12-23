import { clerkMiddleware, createRouteMatcher } from "@clerk/nextjs/server";

// Proxy (formerly "middleware" in Next.js ≤15): every route needs a Clerk session
// except sign-in. Role checks (client vs team) happen on the server in each page
// and route handler via src/lib/auth.ts, because they need the database.
// /live and /api/live are the public, read-only demo board (masked data only).
const isPublic = createRouteMatcher(["/sign-in(.*)", "/no-access", "/live", "/api/live"]);

// OPEN_TEAM_VIEW=true (demo): no sign-in, everyone sees the team view, and nothing can be changed:
// every request other than GET/HEAD is refused here, which covers API routes and server actions alike.
// OPEN_TEAM_VIEW=full also allows changes (demo on a borrowed laptop; sends still go only to the test inbox).
const open = process.env.OPEN_TEAM_VIEW === "true" || process.env.OPEN_TEAM_VIEW === "full";
const readOnly = process.env.OPEN_TEAM_VIEW === "true";

export default clerkMiddleware(async (auth, req) => {
  if (open) {
    if (readOnly && req.method !== "GET" && req.method !== "HEAD") {
      return Response.json({ error: "Read-only demo: changes are turned off" }, { status: 403 });
    }
    return;
  }
  if (!isPublic(req)) await auth.protect();
});

export const config = {
  matcher: [
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    "/(api|trpc)(.*)",
  ],
};
