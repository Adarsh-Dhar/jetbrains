import { readFile } from "node:fs/promises";
import { join } from "node:path";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const url = new URL(request.url);
  if (url.searchParams.get("embedded") !== "1" || !url.searchParams.get("planId")) {
    return Response.redirect(new URL("/plans", request.url), 303);
  }
  const html = (await readFile(join(process.cwd(), "strategy-studio.html"), "utf8"))
    .replaceAll("/app/public/strategy-ai.js", "/strategy-ai.js")
    .replaceAll("/app/public/plan-store.js", "/plan-store.js");

  return new Response(html, {
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
    },
  });
}