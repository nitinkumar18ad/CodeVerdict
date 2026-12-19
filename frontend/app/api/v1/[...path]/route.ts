import { isIP } from "node:net";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const maxDuration = 60;

function error(message: string, status: number) {
  return Response.json(
    { message },
    { status, headers: { "Cache-Control": "private, no-store" } },
  );
}

// Only this server route knows the origin credential. Keep cookies on the web domain.
async function proxy(request: Request) {
  const hosted = process.env.VERCEL === "1";
  const origin =
    process.env.CODEVERDICT_API || (hosted ? "" : "http://127.0.0.1:8000");
  const token = process.env.CODEVERDICT_PROXY_TOKEN || "";
  if (
    hosted &&
    (process.env.VERCEL_ENV !== "production" ||
      !/^https:\/\/[a-z0-9.-]+$/.test(origin) ||
      !/^[0-9a-f]{64}$/.test(token))
  ) {
    return error("This deployment has no production backend configured.", 503);
  }
  const url = new URL(request.url);
  if (!/^\/api\/v1\/[a-zA-Z0-9_/-]+$/.test(url.pathname)) {
    return error("Unknown endpoint", 404);
  }
  const headers = new Headers();
  for (const key of [
    "content-type",
    "origin",
    "x-csrf-token",
    "idempotency-key",
  ]) {
    const value = request.headers.get(key);
    if (value) headers.set(key, value);
  }
  const cookies = (request.headers.get("cookie") || "")
    .split(/;\s*/)
    .filter((s) => /^codeverdict_(oauth|session)=/.test(s));
  if (cookies.length) headers.set("cookie", cookies.join("; "));
  if (token) {
    headers.set("x-codeverdict-proxy", token);
    const client =
      request.headers.get("x-forwarded-for")?.split(",")[0].trim() || "";
    headers.set("x-codeverdict-client", isIP(client) ? client : "unknown");
  }

  try {
    const body = request.body ? await request.arrayBuffer() : undefined;
    if (body && body.byteLength > 65536) return error("Request too large", 413);
    const upstream = await fetch(origin + url.pathname + url.search, {
      method: request.method,
      headers,
      body,
      redirect: "manual",
      signal: AbortSignal.timeout(45000),
      cache: "no-store",
    });
    const output = new Headers({ "Cache-Control": "private, no-store" });
    for (const key of [
      "content-type",
      "location",
      "retry-after",
      "content-disposition",
    ]) {
      const value = upstream.headers.get(key);
      if (value) output.set(key, value);
    }
    for (const value of upstream.headers.getSetCookie())
      output.append("set-cookie", value);
    return new Response(upstream.body, {
      status: upstream.status,
      headers: output,
    });
  } catch {
    return error("The review service is temporarily unavailable.", 503);
  }
}

export { proxy as GET, proxy as POST, proxy as PUT, proxy as DELETE };
