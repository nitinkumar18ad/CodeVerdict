import assert from "node:assert/strict";
import { test } from "node:test";
import { GET, POST } from "../app/api/v1/[...path]/route.ts";

const origin = "https://web.example.org";
const backend = "https://api.example.org";
const token = "b".repeat(64);
const request = (path, options) =>
  new Request(origin + "/api/v1/" + path, options);

test("production proxy isolates the backend and preserves OAuth cookies", async (t) => {
  Object.assign(process.env, {
    VERCEL: "1",
    VERCEL_ENV: "production",
    CODEVERDICT_API: backend,
    CODEVERDICT_PROXY_TOKEN: token,
  });
  const calls = [];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    calls.push([url, init]);
    const headers = new Headers({
      location: origin + "/",
      "x-backend": "private",
    });
    headers.append("set-cookie", "codeverdict_oauth=; Max-Age=0; Secure");
    headers.append(
      "set-cookie",
      "codeverdict_session=session; HttpOnly; Secure",
    );
    return new Response(null, { status: 303, headers });
  });
  const path = "auth/github/callback?code=fixture&state=test";
  const reply = await GET(
    request(path, {
      headers: {
        cookie: "foreign=private; codeverdict_oauth=abc",
        "x-codeverdict-proxy": "attacker",
        "x-codeverdict-client": "untrusted",
        "x-forwarded-for": "192.0.2.2",
        authorization: "irrelevant",
      },
    }),
  );
  assert.equal(reply.status, 303);
  assert.equal(reply.headers.get("location"), origin + "/");
  assert.equal(reply.headers.getSetCookie().length, 2);
  assert.equal(reply.headers.has("x-backend"), false);
  const [[url, init]] = calls;
  assert.equal(url, backend + "/api/v1/" + path);
  assert.equal(init.redirect, "manual");
  assert.equal(init.headers.get("cookie"), "codeverdict_oauth=abc");
  assert.equal(init.headers.get("x-codeverdict-proxy"), token);
  assert.equal(init.headers.get("x-codeverdict-client"), "192.0.2.2");
  assert.equal(init.headers.has("authorization"), false);
  assert.equal(
    (
      await POST(
        request("repositories", { method: "POST", body: "x".repeat(65537) }),
      )
    ).status,
    413,
  );
  process.env.VERCEL_ENV = "preview";
  assert.equal((await GET(request("auth/session"))).status, 503);
  process.env.VERCEL_ENV = "production";
  process.env.CODEVERDICT_API = "http://127.0.0.1:8000";
  assert.equal((await GET(request("auth/session"))).status, 503);
  process.env.CODEVERDICT_API = backend;
  delete process.env.CODEVERDICT_PROXY_TOKEN;
  assert.equal((await GET(request("auth/session"))).status, 503);
  assert.equal(calls.length, 1);
});
