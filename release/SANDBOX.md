# CodeVerdict on Vercel Hobby

This deployment runs the public, read-only review service on demand. It uses the real PostgreSQL database, Qdrant, worker and isolated Docker scanners. No separate server or AI key is required. Use it for a personal non-commercial project within the [Hobby terms](https://vercel.com/docs/plans/hobby) and [Sandbox limits](https://vercel.com/docs/vercel-sandbox/pricing). There is no guaranteed uptime or automatic paid fallback.

## Deploy

1. Import the repository into a personal Hobby project. Use Next.js with the root directory set to `frontend`, Node 24, npm and the default `npm run build`. Enable source files outside the root directory in the build settings. The build needs the Python packages and scanner definitions in the same checkout. Keep Vercel system environment variables and OIDC available to production functions.
2. Connect `codeverdict.nitinkumar.dev` to Production. Copy the exact CNAME target from Vercel to the DNS provider for the `codeverdict` subdomain. Wait for a valid TLS certificate.
3. Register a separate GitHub OAuth application with homepage `https://codeverdict.nitinkumar.dev` and callback `https://codeverdict.nitinkumar.dev/api/v1/auth/github/callback`. Keep localhost separate.
4. Set production variables `APP_ORIGIN=https://codeverdict.nitinkumar.dev`, `GITHUB_CLIENT_ID` and a **sensitive** `GITHUB_CLIENT_SECRET`. Never prefix these values with NEXT_PUBLIC or copy local settings into Vercel. Leave `CODEVERDICT_API` and `CODEVERDICT_PROXY_TOKEN` unset. Redeploy production after a change. Rotating the secret requires users to sign in again.
5. In a new browser, verify GitHub sign-in, choose a public repository, start a review and check file counts, all measured scores, history and sign-out. After a pause, verify that signing in again restores the same history. Anonymous visits and previews cannot wake the scanner.

## Operation and limits

The first valid GitHub callback starts a named Sandbox. Installation and image builds can take a few minutes. Later requests reuse it. If the function times out, allow installation to finish, then retry sign-in. Monitor the Vercel Sandbox and Functions usage dashboards. Free quota exhaustion can pause reviews until the next reset. A long review can span sessions and be retried by the worker after the job lease expires.

Only port 8000 is exposed. Application requests require a server-derived proxy credential and FastAPI validates session ownership. GitHub sign-in is read-only. The Docker socket is available only to the trusted worker. Repository files go to network-disabled scanners via stdin. CodeVerdict does not run the submitted project's build scripts.

On a threaded cgroup v2 Sandbox, Docker rejects container-wide memory and CPU quotas. CodeVerdict pins each scan to one CPU, caps the container at 64 processes, and sets per-process limits of 384 MiB of data and 25 CPU seconds. ESLint runs without JIT and with a 224 MiB old-space limit. The worker still enforces the 35-second wall-clock timeout. Per-process data limits are different from a total memory cap. Other hosts retain the original 512 MiB container quota and one-CPU quota.

PostgreSQL and Qdrant store data under `/var/lib/codeverdict` inside `codeverdict-web`. Vercel snapshots the filesystem on stop. The service retains one snapshot without a scheduled expiration. The snapshot alone is a single point of failure. Configure the separate backup below before sharing the link. For independent hosting and offsite storage see the [separate Docker deployment](PUBLIC.md).

## Free hosting limits

The hosted API accepts up to four queued or running reviews and 30 review starts across all accounts in a rolling 24 hours. Limits are checked inside a PostgreSQL transaction. The existing ten reviews per account per hour still apply. Attempts rejected for a full queue or daily capacity have a Retry-After header. Reading reports does not consume a review slot. These are application limits, not a Vercel usage meter. Large repositories, cold starts, storage and other projects on the same account can use the remaining allowance sooner. The daily check also uses free resources.

## Daily recovery check

After the first successful sign-in, stop the named sandbox when idle, retaining its snapshot. Create a private Vercel Drive named `codeverdict-backups` in the same project and region and mount it read-write at `/mnt/codeverdict-backups` on `codeverdict-web`. Do not mount this path into application or scanner containers. Configure a sensitive production-only `CRON_SECRET` of at least 32 random characters and redeploy. Once configured, the app requires the existing sandbox. If a snapshot disappears, recover it before serving traffic.

Vercel invokes `/api/v1/maintenance` daily during the 03 UTC hour. A successful check returns 204 and no archive is sent over HTTP. A failure returns 503. Check the Vercel logs manually. There are no scheduled GitHub workflows or external alerts. The job verifies readiness, exports PostgreSQL and restores to a disposable database before publishing one checksum-named archive per UTC date. It retains the last seven successful dates and limits each archive to 64 MiB. Loss of the drive, provider account or free allowance can still prevent recovery.

Treat backups as private. They include GitHub identifiers, repository references, preferences and reports. They exclude session records, credentials, transient worker state and derived search data. Removal from the app does not purge existing archives until they rotate. A prolonged outage can extend that interval.

## Recovery drill

1. Pause writes. Preserve the source VM and the drive. Mount a read-only snapshot of the drive on an isolated recovery VM with compatible PostgreSQL 17 and a fresh database. Pick the most recent known-good archive from `postgres/`. Verify its SHA-256 against the suffix in the filename.
2. Restore into the fresh database using `pg_restore --exit-on-error --no-owner --no-privileges -U codeverdict -d codeverdict "$archive"`. Never restore over the running database. Check schema version and report counts, confirm that sessions are empty, and reapply deletions made since the backup.
3. Run the normal startup sequence to apply migrations, provision the restricted database role and initialize vectors. Rebuild search indexes separately if used. Verify readiness and a saved report with a fresh login before switching traffic. Keep the old VM until verification succeeds.

For an emergency stop, remove the production OAuth credentials from the project, redeploy, revoke the OAuth secret on GitHub and stop the sandbox. Keep its snapshot if you need the database. Never paste secret values, user sessions or OAuth codes into logs or support messages.
