import { readFile } from "node:fs/promises";
import { join } from "node:path";

export const dynamic = "force-dynamic";

export async function GET() {
  const html = (await readFile(join(process.cwd(), "strategy-studio.html"), "utf8"))
    .replaceAll("/app/public/strategy-ai.js", "/strategy-ai.js");

  return new Response(html, {
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
    },
  });
}