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

PostgreSQL and Qdrant store data under `/var/lib/codeverdict` inside `codeverdict-web`. Vercel snapshots the filesystem on stop. The service retains one snapshot without a scheduled expiration. **Deleting the sandbox or losing its snapshot can erase review history.** This is not a backup service. For durable offsite backups and an always-on host use the [separate Docker deployment](PUBLIC.md).

For an emergency stop, remove the production OAuth credentials from the project, redeploy, revoke the OAuth secret on GitHub and stop the sandbox. Keep its snapshot if you need the database. Never paste secret values, user sessions or OAuth codes into logs or support messages.
