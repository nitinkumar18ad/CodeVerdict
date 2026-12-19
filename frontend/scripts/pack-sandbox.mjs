// Package just the server code. Never include a checkout, local configuration or keys.
import { execFileSync } from "node:child_process";
import { readdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

if (
  process.env.CODEVERDICT_BUILD_SANDBOX === "1" ||
  (process.env.VERCEL_ENV === "production" && !process.env.CODEVERDICT_API)
) {
  const files = [
    "requirements.lock",
    "alembic.ini",
    "scripts/worker.py",
    "scripts/runtime_role.py",
    "scanners/.dockerignore",
    "scanners/Dockerfile",
    "scanners/lint.cjs",
    "scanners/worker.py",
    "scanners/package.json",
    "scanners/package-lock.json",
    "release/sandbox/Dockerfile",
    "release/sandbox/start.sh",
  ];
  for (const dir of [
    "backend/src/codeverdict_api",
    "packages/analysis-engine/src/codeverdict",
    "packages/storage/src/codeverdict_storage",
    "packages/storage/migrations",
    "packages/storage/migrations/versions",
  ]) {
    for (const entry of readdirSync(resolve("..", dir), {
      withFileTypes: true,
    })) {
      if (entry.isFile() && /^[a-zA-Z0-9_]+\.py$/.test(entry.name)) {
        files.push(dir + "/" + entry.name);
      }
    }
  }
  const archive = execFileSync(
    "tar",
    [
      "--sort=name",
      "--mtime=@0",
      "--owner=0",
      "--group=0",
      "-czf",
      "-",
      ...files.sort(),
    ],
    { cwd: resolve(".."), maxBuffer: 2 * 1024 * 1024 },
  );
  writeFileSync("sandbox-runtime.tgz", archive);
}
