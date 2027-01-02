import { NextRequest, NextResponse } from "next/server";

const SESSION_COOKIE = "planproof_session";
const BACKEND = (process.env.PLANPROOF_API_TARGET ?? "http://127.0.0.1:8000").replace(/\/$/, "");

function redirectToSignIn(request: NextRequest, reason: "login" | "unavailable") {
  const url = new URL("/signin", request.url);
  url.searchParams.set("reason", reason);
  url.searchParams.set("next", `${request.nextUrl.pathname}${request.nextUrl.search}`);
  return NextResponse.redirect(url);
}

export async function middleware(request: NextRequest) {
  const path = request.nextUrl.pathname;
  if (
    path === "/signin"
    || path.startsWith("/api/")
    || path.startsWith("/_next/")
    || path === "/plan-store.js"
    || path === "/strategy-ai.js"
    || path === "/favicon.ico"
  ) {
    return NextResponse.next();
  }

  const session = request.cookies.get(SESSION_COOKIE)?.value;
  if (!session) return redirectToSignIn(request, "login");

  try {
    const response = await fetch(`${BACKEND}/api/auth/me`, {
      headers: { cookie: `${SESSION_COOKIE}=${encodeURIComponent(session)}` },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    if (!response.ok) return redirectToSignIn(request, response.status >= 500 ? "unavailable" : "login");
    const account = await response.json();
    if (account?.user) return NextResponse.next();
    return redirectToSignIn(request, "login");
  } catch {
    return redirectToSignIn(request, "unavailable");
  }
}

export const config = {
  matcher: ["/((?!api/|_next/static|_next/image).*)"],
};