# Deploy CodeVerdict

The site runs on Vercel. A separate Linux host runs the FastAPI service, PostgreSQL, Qdrant and an isolated Docker scanner. The worker stays available when the developer's PC is off. Public users sign in with GitHub and can select or paste public GitHub repositories. A deployed website URL needs a matching source repository. Reviews use static checks and never call a paid model. GitHub comments and webhook processing are disabled in this profile.

## Addresses and credentials

| Setting | Production value |
| --- | --- |
| Vercel project | `codeverdict` |
| Vercel root directory | `frontend`, Next.js, Node 24, default build settings |
| Website and GitHub OAuth homepage | https://codeverdict.nitinkumar.dev |
| GitHub OAuth callback | https://codeverdict.nitinkumar.dev/api/v1/auth/github/callback |
| Backend hostname | `api-codeverdict.nitinkumar.dev` |
| Server `APP_ORIGIN` | `https://codeverdict.nitinkumar.dev` |
| Server `API_DOMAIN` | `api-codeverdict.nitinkumar.dev` |
| Vercel production `CODEVERDICT_API` | `https://api-codeverdict.nitinkumar.dev` |
| Vercel production `CODEVERDICT_PROXY_TOKEN` | The generated value of the same name in the server's `.env.public` |

Register a [separate GitHub OAuth App](https://github.com/settings/applications/new) called CodeVerdict. Enter its client ID and secret on the backend only. Keep the development app and localhost callback for local work. Never copy development settings onto the server or put credentials in chat, Git, deploy logs or a `NEXT_PUBLIC_` variable. Keep production variables unavailable to preview deployments.

## Private staging

Use a dedicated Linux VM with persistent disk, Python 3.13, Docker Engine and Compose v2. Start with two CPUs and 4 GB RAM for one scanner, then size it from measured queue time and disk usage. This is a starting estimate. Allow inbound web traffic only on TCP 80 and 443 and restrict administration to trusted access. Use a trusted, reviewed checkout owned by the administrator at `/opt/codeverdict`. Only the administrator should be able to modify code executed by the backup service. Use a separate unprivileged account named `codeverdict` for the worker.

Run the following from the repository root as the deployment administrator. The release and virtual environment must be readable by the worker. Keep the secret files private.

```sh
cd /opt/codeverdict
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install --no-build-isolation --no-deps -e packages/analysis-engine -e packages/storage -e backend -e mcp-server
.venv/bin/python -m pip check
.venv/bin/python -m scripts.public init
```

Edit `.env.public` privately. Supply the two server addresses above, `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`. Leave the generated database passwords and proxy token in place. The separate `codeverdict-public` Compose project uses fresh volumes and loopback ports 55433, 56334 and 8001. Do not reuse a development database. First-time staging creates the schema and grants a restricted database role. Back up an existing installation before staging an upgrade.

```sh
.venv/bin/python -m scripts.public check
.venv/bin/python -m scripts.public stage
.venv/bin/python -m scripts.public worker-settings
install -d -o codeverdict -g codeverdict -m 700 /home/codeverdict/.config/codeverdict
install -o codeverdict -g codeverdict -m 600 .env.worker /home/codeverdict/.config/codeverdict/worker.env
loginctl enable-linger codeverdict
```

Install [rootless Docker](https://docs.docker.com/engine/security/rootless/) for the worker account with cgroup v2 limits enabled. Keep the account out of the host Docker group. The API and web containers have no Docker socket. In a login session as `codeverdict`, run the following. The rootless daemon has a separate image store.

```sh
cd /opt/codeverdict
export DOCKER_HOST="unix://$XDG_RUNTIME_DIR/docker.sock"
docker build -t codeverdict-scanners:1 scanners
mkdir -p ~/.config/systemd/user
install -m 644 release/codeverdict-worker.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now docker.service codeverdict-worker.service
```

On updates, rebuild the rootless scanner and run `systemctl --user restart codeverdict-worker.service` after replacing its settings. The worker checks Python and TypeScript scanners before it registers. For temporary foreground tests only, `python -m scripts.public worker` runs a supervised worker under the current account. Run a single worker.

Back in the administrator session, start the API. These checks verify that the worker responds, direct clients cannot access the session, and the OAuth redirect and secure cookie match the configured origin.

```sh
.venv/bin/python -m scripts.public start
.venv/bin/python -m scripts.public status
install -m 644 release/codeverdict-backup.service release/codeverdict-backup.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now codeverdict-backup.timer
systemctl start codeverdict-backup.service
```

## Publish after staging passes

1. Point the `api-codeverdict` DNS record at the backend IP. Remove conflicting records only after confirming their purpose. Leave the apex, www and other projects alone.
2. Run `.venv/bin/python -m scripts.public publish` on the server to start Caddy and request HTTPS. Check `https://api-codeverdict.nitinkumar.dev/api/v1/ready` for four true checks. Direct requests to `/api/v1/auth/session` should return 403.
3. In [Vercel](https://vercel.com/new), import the reviewed Git revision, select `frontend` and set the two production variables above. Deploy the same revision as the backend. The default branch might still hold older code. Check the production branch or commit before deployment. The API proxy rejects preview deployments.
4. Add `codeverdict.nitinkumar.dev` in the project's domain settings. At the DNS provider, use the exact target and verification records Vercel supplies for that subdomain. Wait for HTTPS and verification. Ensure production access permits public visitors.
5. Test in a private browser. Sign in with GitHub, start a review of `nitinkumar18ad/Crisis-Scope`, check all eight scores, retry the pinned commit, delete the test report, and sign out. Verify a second account sees only its own history. A failed live login or a missing worker blocks launch.

## Operations and rollback

- Monitor `https://codeverdict.nitinkumar.dev/api/v1/ready` from outside the host. Alert on non-200 responses, failed backups, disk pressure and a growing queue. A scanner heartbeat expires after 90 seconds. Public admission stops when it is stale. A job lease lasts 120 seconds. Inspect `journalctl --user -u codeverdict-worker.service` as the worker user.
- The API permits one active review per user, ten submissions per account per rolling hour, 100 total per rolling hour and 24 active or queued jobs. Deleting a report does not reset these limits. GitHub has its own quota. Do not log OAuth callback query strings, cookies, secrets or repository source.
- The timer writes dated PostgreSQL dumps and checksums to `backups/public`. Encrypt and copy them off the VM, limit retention and monitor disk space. Never serve backups from the frontend. The dump excludes login sessions and transient worker heartbeats. Test restoration in a separate environment with the matching code revision. Use `scripts.recovery.restore` with the public project environment and a fresh `restore_` name. It rebuilds vectors and cancels in-flight jobs.
- For rollback, run `.venv/bin/python -m scripts.public unpublish` to stop the edge, drain or cancel jobs, stop the worker and back up before changing revisions. Restore the prior matching backend, database, worker image and Vercel deployment. Verify the staging checks before reopening. Never use `docker compose down -v` on a live installation.
- When rotating GitHub credentials, regenerate the limited worker settings, reinstall them, restart the worker, and recreate the API. Rotate the proxy token on the server and Vercel together. Redeploy the Vercel production build after environment changes.
