import { createHash, createHmac, randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";
import { join } from "node:path";

const minute = 60_000;
const install = `
  set -eu
  exec 9>/run/cv-install.lock
  flock -w 130 9
  if ! command -v dockerd >/dev/null || ! command -v docker >/dev/null; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -y --no-install-recommends docker.io docker-buildx curl openssl
  fi`;
const daemon = `
  docker info >/dev/null 2>&1 && exit 0
  exec flock -n /run/cv-daemon.lock dockerd --bridge=none --iptables=false --ip6tables=false --ip-forward=false`;
const boot = `
  set -eu
  dir=$(mktemp -d)
  trap 'rm -f -- "$1"; rm -rf -- "$dir"' EXIT
  tar -xzf "$1" -C "$dir"
  cd "$dir"
  exec 8>/run/cv-boot.lock
  flock -w 230 8
  bash release/sandbox/start.sh "$2"`;

export function proxyKey(secret) {
  return createHmac("sha256", secret)
    .update("codeverdict/sandbox-proxy/v1")
    .digest("hex");
}
async function sdk(options, existing) {
  const { Sandbox } = await import("@vercel/sandbox");
  // getOrCreate can silently replace a VM whose snapshot has disappeared.
  if (existing) return Sandbox.get({ name: options.name, resume: true });
  return Sandbox.getOrCreate(options);
}
async function bundle() {
  return readFile(join(process.cwd(), "sandbox-runtime.tgz"));
}
async function checked(sandbox, step, script, args = [], env = {}) {
  const command = await sandbox.runCommand({
    cmd: "bash",
    args: ["-c", script, "codeverdict", ...args],
    sudo: true,
    env,
  });
  if (command.exitCode !== 0) {
    // Do not log raw CLI output, request URLs, environment or provider error objects.
    throw new Error(
      "Sandbox " + step + " failed with exit " + command.exitCode,
    );
  }
}

export async function startSandbox(env, get = sdk, pack = bundle) {
  const content = await pack();
  const sandbox = await get({
    name: "codeverdict-web",
    resume: true,
    persistent: true,
    timeout: 12 * minute,
    resources: { vcpus: 2 },
    ports: [8000],
    snapshotExpiration: 0,
    keepLastSnapshots: { count: 1, expiration: 0, deleteEvicted: true },
  }, Boolean(env.CRON_SECRET));
  const origin = sandbox.domain(8000);
  if (!/^https:\/\/[a-z0-9.-]+$/.test(origin))
    throw new Error("Invalid sandbox domain");
  const remaining = sandbox.expiresAt?.getTime() - Date.now();
  if (remaining < 4 * minute) {
    // Hobby caps each session. Resume from its snapshot after the deadline.
    await sandbox.extendTimeout(6 * minute).catch(() => {});
  }
  const token = proxyKey(env.GITHUB_CLIENT_SECRET);
  const hash = createHash("sha256").update(content).digest("hex");
  const file = "/tmp/cv-" + randomUUID() + ".tgz";
  await checked(sandbox, "install", install);
  await sandbox.runCommand({
    cmd: "bash",
    args: ["-c", daemon],
    sudo: true,
    detached: true,
  });
  await sandbox.writeFiles([{ path: file, content }]);
  await checked(sandbox, "startup", boot, [file, hash], {
    APP_ORIGIN: env.APP_ORIGIN,
    GITHUB_CLIENT_ID: env.GITHUB_CLIENT_ID,
    GITHUB_CLIENT_SECRET: env.GITHUB_CLIENT_SECRET,
    CODEVERDICT_PROXY_TOKEN: token,
  });
  return {
    sandbox,
    origin,
    token,
    until: Math.min(
      sandbox.expiresAt?.getTime() ?? Infinity,
      Date.now() + minute,
    ),
  };
}

export function connectOnce(start = startSandbox) {
  let pending, cached;
  return async (env) => {
    if (cached && cached.until > Date.now()) return cached;
    if (!pending) pending = start(env);
    const current = pending;
    try {
      cached = await current;
      if (cached.until <= Date.now())
        throw new Error("Sandbox paused during startup");
      return cached;
    } finally {
      if (pending === current) pending = undefined;
    }
  };
}

export const backend = connectOnce();
