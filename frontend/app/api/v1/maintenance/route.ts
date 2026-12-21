import { timingSafeEqual } from "node:crypto";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { backend } from "../[...path]/sandbox.mjs";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const maxDuration = 300;

function reply(status: number) {
  return new Response(null, {
    status,
    headers: { "Cache-Control": "private, no-store" },
  });
}

export async function GET(request: Request) {
  const secret = process.env.CRON_SECRET;
  const provided = Buffer.from(request.headers.get("authorization") || "");
  const expected = Buffer.from("Bearer " + secret);
  if (
    process.env.VERCEL_ENV !== "production" ||
    process.env.CODEVERDICT_API ||
    !secret ||
    secret.length < 32 ||
    provided.length !== expected.length ||
    !timingSafeEqual(provided, expected)
  ) {
    return reply(401);
  }
  try {
    const script = await readFile(join(process.cwd(), "scripts/backup.sh"), "utf8");
    const { sandbox } = await backend(process.env);
    const result = await sandbox.runCommand({
      cmd: "bash",
      args: ["-c", script],
      sudo: true,
    });
    if (result.exitCode !== 0) throw new Error("Backup incomplete");
    return reply(204);
  } catch {
    console.error("CodeVerdict maintenance failed");
    return reply(503);
  }
}
