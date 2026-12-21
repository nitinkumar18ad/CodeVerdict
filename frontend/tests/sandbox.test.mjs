import assert from "node:assert/strict";
import { test } from "node:test";
import { createHash } from "node:crypto";
import { GET } from "../app/api/v1/[...path]/route.ts";
import { access, sealCookie } from "../app/api/v1/[...path]/access.mjs";
import { connectOnce, startSandbox } from "../app/api/v1/[...path]/sandbox.mjs";

const env = {
  APP_ORIGIN: "https://public.example.org",
  GITHUB_CLIENT_ID: "client",
  GITHUB_CLIENT_SECRET: "fixture-only",
  VERCEL: "1",
  VERCEL_ENV: "production",
};
const url = (path) => new URL("/api/v1/" + path, env.APP_ORIGIN);
test("anonymous traffic cannot start the scanner, and previews fail closed", async () => {
  Object.assign(process.env, env);
  delete process.env.CODEVERDICT_API;
  const result = await GET(new Request(url("auth/session")));
  assert.deepEqual(await result.json(), { login: null, configured: true });
  for (const path of ["ready", "repositories", "health"]) {
    const req = new Request(url(path), {
      headers: { cookie: "codeverdict_session=fake" },
    });
    assert.equal((await GET(req)).status, 401);
  }
  delete process.env.GITHUB_CLIENT_SECRET;
  assert.equal(
    (await (await GET(new Request(url("auth/session")))).json()).configured,
    false,
  );
  assert.equal((await GET(new Request(url("auth/github")))).status, 503);
  process.env.VERCEL_ENV = "preview";
  assert.equal((await GET(new Request(url("auth/github")))).status, 503);
});
test("PKCE matches FastAPI, cookies expire and state is checked before boot", () => {
  const login = url("auth/github");
  const reply = access(new Request(login), login, [], env);
  const github = new URL(reply.headers.get("location"));
  assert.equal(github.origin, "https://github.com");
  const header = reply.headers.get("set-cookie");
  assert.match(header, /HttpOnly.*Secure/);
  const cookie = header.split(";")[0];
  const verifier = cookie.split(".")[0].split("=")[1];
  assert.equal(
    github.searchParams.get("code_challenge"),
    createHash("sha256").update(verifier).digest("base64url"),
  );
  const callback = url("auth/github/callback");
  assert.equal(github.searchParams.get("redirect_uri"), callback.href);
  callback.searchParams.set("code", "test");
  callback.searchParams.set(
    "state",
    createHash("sha256")
      .update("state/" + verifier)
      .digest("hex"),
  );
  const check = () => access(new Request(callback), callback, [cookie], env);
  assert.deepEqual(check(), ["codeverdict_oauth=" + verifier]);
  callback.searchParams.set("state", "wrong");
  assert.equal(check().status, 303);
  const session = url("auth/session");
  const read = (c) =>
    access(new Request(session), session, [c.split(";")[0]], env);
  const valid = sealCookie(
    "codeverdict_session=token; Secure",
    env.GITHUB_CLIENT_SECRET,
  );
  assert.deepEqual(read(valid), ["codeverdict_session=token"]);
  assert.ok(read(valid.replace("token", "fake")) instanceof Response);
  assert.ok(
    read(
      sealCookie(
        "codeverdict_session=token; Secure",
        env.GITHUB_CLIENT_SECRET,
        0,
      ),
    ) instanceof Response,
  );
  assert.equal(
    sealCookie("codeverdict_session=; Max-Age=0", env.GITHUB_CLIENT_SECRET),
    "codeverdict_session=; Max-Age=0",
  );
});
test("one persistent VM, bounded retention, no secrets in commands or bundle", async () => {
  const commands = [];
  let attempts = 0;
  const get = async (options) => {
    attempts++;
    assert.equal(options.persistent, true);
    assert.equal(options.resume, true);
    assert.deepEqual(options.ports, [8000]);
    assert.equal(options.keepLastSnapshots.count, 1);
    return {
      domain: () => "https://private.example.org",
      expiresAt: new Date(Date.now() + 500000),
      runCommand: async (cmd) => {
        commands.push(cmd);
        return { exitCode: 0 };
      },
      writeFiles: async ([file]) =>
        assert.equal(file.content.toString(), "payload"),
    };
  };
  const connect = connectOnce((config) =>
    startSandbox(config, get, async () => Buffer.from("payload")),
  );
  const [first, second] = await Promise.all([connect(env), connect(env)]);
  assert.equal(first, second);
  assert.equal((await connect(env)).origin, "https://private.example.org");
  assert.equal(attempts, 1);
  assert.match(first.token, /^[a-f0-9]{64}$/);
  assert.equal(commands.length, 3);
  assert.ok(
    commands.every(
      (c) => !JSON.stringify(c.args).includes(env.GITHUB_CLIENT_SECRET),
    ),
  );
  assert.equal(commands.at(-1).env.CODEVERDICT_PROXY_TOKEN, first.token);
  assert.equal(
    commands.at(-1).env.GITHUB_CLIENT_SECRET,
    env.GITHUB_CLIENT_SECRET,
  );
});
test("a failed boot never poisons subsequent retries", async () => {
  let tries = 0;
  const connect = connectOnce(async () => {
    if (tries++ === 0) throw new Error("paused");
    return { origin: "ok", until: Date.now() + 10000 };
  });
  await assert.rejects(connect(env), /paused/);
  assert.equal((await connect(env)).origin, "ok");
});

test("a backed-up deployment must not recreate a missing database", async () => {
  const get = async (options, existing) => {
    assert.equal(options.name, "codeverdict-web");
    assert.equal(existing, true);
    throw new Error("snapshot unavailable");
  };
  await assert.rejects(
    startSandbox({ ...env, CRON_SECRET: "fixture" }, get, async () => Buffer.from("stub")),
    /snapshot unavailable/,
  );
});
