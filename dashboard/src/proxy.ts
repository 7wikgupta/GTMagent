import { clerkMiddleware, createRouteMatcher } from "@clerk/nextjs/server";

// Proxy (formerly "middleware" in Next.js ≤15): every route needs a Clerk session
// except sign-in. Role checks (client vs team) happen on the server in each page
// and route handler via src/lib/auth.ts, because they need the database.
const isPublic = createRouteMatcher(["/sign-in(.*)", "/no-access", "/forbidden"]);

export default clerkMiddleware(async (auth, req) => {
  if (!isPublic(req)) await auth.protect();
});

export const config = {
  matcher: [
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    "/(api|trpc)(.*)",
  ],
};
