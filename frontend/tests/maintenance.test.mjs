import assert from "node:assert/strict";
import { test } from "node:test";
import { GET } from "../app/api/v1/maintenance/route.ts";

test("only the production scheduler can request a backup", async () => {
  const secret = "a".repeat(48);
  const call = async (token) => {
    const headers = { authorization: "Bearer " + token };
    const result = await GET(new Request("https://example.org/api/v1/maintenance", { headers }));
    assert.equal(result.status, 401);
    assert.equal(result.headers.get("cache-control"), "private, no-store");
    assert.equal(await result.text(), "");
  };
  process.env.VERCEL_ENV = "production";
  delete process.env.CRON_SECRET;
  await call("undefined");
  process.env.CRON_SECRET = secret;
  await call("");
  await call("b".repeat(48));
  process.env.VERCEL_ENV = "preview";
  await call(secret);
});
