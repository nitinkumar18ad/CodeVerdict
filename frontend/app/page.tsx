"use client";
import { useState, useEffect, useMemo } from "react";
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Plus,
  Trash2,
  Settings,
  LogOut,
  GitBranch,
  ChevronDown,
  ExternalLink,
  Search,
  ShieldCheck,
} from "lucide-react";
import { ScoreBreakdown } from "./score-breakdown";
import { RepositoryPicker } from "./repository-picker";
import { Landing, Logo } from "./landing";
import { Button } from "../components/ui/button";
type Data = Record<string, any>;
const api = "/api/v1";
let csrf = "";
async function request(
  path: string,
  method = "GET",
  body?: Data,
  key?: string,
) {
  const r = await fetch(api + path, {
    method,
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrf,
      ...(key ? { "Idempotency-Key": key } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (r.status === 204) return {};
  const value = await r.json().catch(() => ({
    message: "The API is unavailable. Check the server connection.",
  }));
  if (!r.ok) {
    if (r.status === 401) location.reload();
    const retry = Number(r.headers.get("retry-after"));
    if ((r.status === 429 || r.status === 503) && retry > 0 && retry <= 86400) {
      const time = new Date(Date.now() + retry * 1000).toLocaleString();
      throw Error((value.message || "Service busy.") + " Try again after " + time + ".");
    }
    throw Error(value.message || "Request failed");
  }
  return value;
}
async function list(path: string) {
  let rows: Data[] = [],
    cursor = 0;
  do {
    const page = await request(path + "?limit=100&cursor=" + cursor);
    rows = rows.concat(page.items);
    cursor = page.next_cursor;
  } while (cursor);
  return rows;
}
const active = (r?: Data) => r && ["running", "queued"].includes(r.state);
const date = (v: number) => new Date(v / 1000000).toLocaleString();
function SettingsPanel({ done }: { done: () => void }) {
  const [rules, setRules] = useState<Data>({});
  const [w, set] = useState<Record<string, number>>({}),
    [defaults, reset] = useState({}),
    [msg, say] = useState("");
  useEffect(() => {
    request("/settings")
      .then((x) => {
        set(x.weights);
        setRules(x.rules);
        reset(x.defaults);
      })
      .catch((e) => say(e.message));
  }, []);
  const sum = Object.values(w).reduce((a, b) => a + b, 0);
  return (
    <section className="box">
      <h2>Scoring weights</h2>
      <p>
        Changes apply to future reviews. Unmeasured categories stay unknown.
      </p>
      <div className="weights">
        {Object.entries(w).map(([name, v]) => (
          <label key={name}>
            {name}
            <input
              type="number"
              min={0}
              max={100}
              value={v}
              onChange={(e) => {
                say("");
                set({ ...w, [name]: Number(e.target.value) });
              }}
            />
          </label>
        ))}
      </div>
      <h2 className="mt-5">Quality gate</h2>
      <p>
        These limits can tighten the built-in checks. Zero disables a minimum.
      </p>
      <div className="weights">
        {["minimum_score", "minimum_coverage"].map((k) => (
          <label key={k}>
            {k === "minimum_score" ? "Minimum score" : "Minimum coverage (%)"}
            <input
              type="number"
              min={0}
              max={100}
              value={rules[k] ?? 0}
              onChange={(e) =>
                setRules({ ...rules, [k]: Number(e.target.value) })
              }
            />
          </label>
        ))}
        <label>
          Block confirmed findings at or above
          <select
            value={rules.block_severity ?? "off"}
            onChange={(e) =>
              setRules({ ...rules, block_severity: e.target.value })
            }
          >
            {["off", "critical", "high", "medium", "low"].map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
        </label>
      </div>
      <p>Only confirmed findings affect the score.</p>
      <div className="row">
        <strong>Total {sum}%</strong>
        <Button
          variant="secondary"
          onClick={() => {
            set(defaults);
            setRules({
              minimum_score: 0,
              minimum_coverage: 0,
              block_severity: "off",
            });
            say("");
          }}
        >
          Reset defaults
        </Button>
        <Button
          disabled={sum !== 100}
          onClick={() =>
            request("/settings", "PUT", { ...w, rules })
              .then(done)
              .catch((e) => say(e.message))
          }
        >
          Save settings
        </Button>
      </div>
      {msg && <p role="alert">{msg}</p>}
    </section>
  );
}
function ReviewAssistant({
  id,
  name,
  sha,
}: {
  id: string;
  name: string;
  sha: string;
}) {
  const [messages, setMessages] = useState<Data[]>([]),
    [draft, setDraft] = useState<Data>(),
    [pulls, show] = useState<Data[]>([]),
    [msg, say] = useState(""),
    [busy, wait] = useState(false),
    [focused, focus] = useState<Data>();
  useEffect(() => {
    request("/pulls")
      .then((x) =>
        show(x.items.filter((p: Data) => p.sha === sha && p.name === name)),
      )
      .catch((e) => say(e.message));
  }, [sha, name]);
  async function perform(fn: () => Promise<void>) {
    wait(true);
    say("");
    try {
      await fn();
    } catch (e) {
      say((e as Error).message);
    } finally {
      wait(false);
    }
  }
  const path = "/runs/" + id;
  return (
    <section className="box">
      <h2>Ask about this review</h2>
      <p>Search the findings and suggested fixes. Answers stay local.</p>
      <div aria-live="polite">
        {messages.map((m, i) => (
          <div className="fix" key={i}>
            <strong>{m.question}</strong>
            <p>{m.message}</p>
            {m.citations.map((c: Data) => (
              <div key={c.id}>
                <p>{c.text}</p>
                <div className="row">
                  <a
                    className="link"
                    target="_blank"
                    rel="noopener noreferrer"
                    href={
                      "https://github.com/" +
                      name +
                      "/blob/" +
                      c.sha +
                      "/" +
                      c.path.split("/").map(encodeURIComponent).join("/") +
                      "#L" +
                      c.start +
                      "-L" +
                      c.end
                    }
                  >
                    {c.path}:{c.start}-{c.end} <ExternalLink size={14} />
                  </a>
                  <Button variant="ghost" onClick={() => focus(c)}>
                    Ask a follow-up
                  </Button>
                </div>
              </div>
            ))}
          </div>
        ))}
      </div>
      {focused && (
        <button className="link" onClick={() => focus(undefined)}>
          Focused on {focused.path}:{focused.start} (clear)
        </button>
      )}
      <form
        className="flex flex-wrap gap-3 mt-3"
        onSubmit={(e) => {
          e.preventDefault();
          const form = e.currentTarget;
          const question = String(new FormData(form).get("question")).trim();
          if (question)
            perform(async () => {
              const reply = await request(path + "/chat", "POST", {
                question,
                finding_id: focused?.id,
              });
              setMessages((prev) => [
                ...prev.slice(-5),
                { question, ...reply },
              ]);
              form.reset();
            });
        }}
      >
        <input
          className="flex-1 min-w-0"
          aria-label="Review question"
          name="question"
          placeholder="What should I fix first?"
          required
          maxLength={500}
        />
        <Button disabled={busy}>Ask</Button>
      </form>
      {pulls.map((p) => (
        <Button
          className="mt-3"
          variant="secondary"
          key={p.number}
          disabled={busy}
          onClick={() =>
            perform(async () =>
              setDraft(
                await request(path + "/pulls/" + p.number + "/preview", "POST"),
              ),
            )
          }
        >
          Preview comment for PR #{p.number}
        </Button>
      ))}
      {draft && (
        <div className="fix">
          <strong>
            {draft.name} #{draft.number}
          </strong>
          <p className="whitespace-pre-wrap break-all">{draft.body}</p>
          <div className="row">
            <Button
              disabled={busy}
              onClick={() =>
                perform(async () => {
                  setDraft(undefined);
                  await request(
                    path + "/pulls/" + draft.number + "/publish",
                    "POST",
                    { token: draft.token, confirm: true },
                  );
                  say("Posted to GitHub.");
                })
              }
            >
              Approve and post on GitHub
            </Button>
            <Button
              variant="secondary"
              disabled={busy}
              onClick={() => setDraft(undefined)}
            >
              Discard
            </Button>
          </div>
        </div>
      )}
      {msg && <p role="status">{msg}</p>}
    </section>
  );
}

function SizeNotice({ data }: { data: Data }) {
  const limits = data.size_limits;
  if (!limits) return null;
  const scanned = Object.keys(data.files).length;
  const skipped = limits.oversized + limits.file_limit + limits.byte_limit;
  return (
    <div className="notice" role="status">
      <strong>
        {scanned
          ? "Partial review"
          : "No files could be checked within the review limits"}
      </strong>
      <p>
        {scanned > 0 &&
          `Checks ran on ${scanned} ${scanned === 1 ? "file" : "files"}. `}
        {skipped > 0 &&
          `CodeVerdict skipped ${skipped} ${skipped === 1 ? "file" : "files"} due to size or file count. `}
        {limits.incomplete_tree &&
          "Some folders could not be listed. Counts cover only the files found. "}
        {scanned > 0 && "Scores apply only to the files checked."}
      </p>
      <p>
        {limits.oversized > 0 &&
          "Files over 256 KiB are excluded to keep each source file intact. "}
        {(limits.file_limit > 0 || limits.byte_limit > 0) &&
          "Smaller source files take priority within 500 files and 10 MiB per review. "}
        {skipped > 0 && "See Checks and exclusions for file names."}
      </p>
    </div>
  );
}

function CheckDetails({ data }: { data: Data }) {
  const [offset, setOffset] = useState(0);
  const [onlySkipped, showSkipped] = useState(false);
  const count = (onlySkipped ? 0 : data.checks.length) + data.exclusions.length;
  const limit = 100;
  const { rows, failed, exclusions } = useMemo(() => {
    const failed = data.checks.filter((c: Data) => c.status !== "ok");
    const skipped: Data[] = [];
    const other: Data[] = [];
    for (const item of data.exclusions) {
      const size = [
        "oversized",
        "review file limit",
        "review byte limit",
      ].includes(item.reason);
      (size ? skipped : other).push(item);
    }
    const ok = data.checks.filter((c: Data) => c.status === "ok");
    return {
      rows: [...failed, ...skipped, ...ok, ...other],
      exclusions: [...skipped, ...other],
      failed: failed.length,
    };
  }, [data]);
  return (
    <details>
      <summary>
        Checks and exclusions · {failed} failed · {data.exclusions.length}{" "}
        skipped
      </summary>
      {data.exclusions.length > 0 && (
        <label className="filter-skipped">
          <input
            type="checkbox"
            checked={onlySkipped}
            onChange={(e) => {
              showSkipped(e.target.checked);
              setOffset(0);
            }}
          />
          Show skipped files only
        </label>
      )}
      {data.assessment && !onlySkipped && (
        <p className="format-totals">
          {Object.entries(data.assessment.formats)
            .map(([kind, n]) => String(n) + " " + kind)
            .join(" · ")}
        </p>
      )}
      {count > limit && (
        <div className="row mt-3">
          <Button
            variant="secondary"
            disabled={!offset}
            onClick={() => setOffset(offset - limit)}
          >
            Previous entries
          </Button>
          <span>
            {offset + 1} to {Math.min(offset + limit, count)} of {count}
          </span>
          <Button
            variant="secondary"
            disabled={offset + limit >= count}
            onClick={() => setOffset(offset + limit)}
          >
            Next entries
          </Button>
        </div>
      )}
      {(onlySkipped ? exclusions : rows)
        .slice(offset, offset + limit)
        .map((c: Data, i: number) => (
          <p key={i}>
            {c.path} · {c.reason || `${c.tool} · ${c.status}`}
          </p>
        ))}
    </details>
  );
}

function Report({ id, name }: { id: string; name: string }) {
  const [data, set] = useState<Data>(),
    [filters, filter] = useState({
      q: "",
      severity: "",
      status: "",
      category: "",
    }),
    [page, show] = useState<Data>(),
    [cursor, move] = useState(0),
    [err, error] = useState("");
  useEffect(() => {
    request("/runs/" + id + "/report")
      .then(set)
      .catch((e) => error(e.message));
  }, [id]);
  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => {
      request(
        "/runs/" +
          id +
          "/findings?" +
          new URLSearchParams({ ...filters, cursor: String(cursor) }),
      )
        .then((p) => {
          if (live) show(p);
        })
        .catch((e) => {
          if (live) error(e.message);
        });
    }, 180);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [id, filters, cursor]);
  if (err) return <p role="alert">{err}</p>;
  if (!data) return <p>Loading report…</p>;
  const quality = data.quality;
  return (
    <>
      <SizeNotice data={data} />
      {data.checks.some((c: Data) => c.status !== "ok") && (
        <p className="notice" role="alert">
          Some checks could not finish. Expand Checks and exclusions to see
          affected files and tools.
        </p>
      )}
      <div className="summary box">
        <div>
          <small>Quality score</small>
          <b>
            {quality.overall ?? "—"} <span>/ 100</span>
          </b>
          <p>{quality.measured_weight}% of weight measured</p>
        </div>
        <div>
          <small>Quality gate</small>
          <b className={quality.gate}>{quality.gate}</b>
          <p>
            {quality.reasons
              .map((r: string) => r.replaceAll("_", " "))
              .join(", ") || "Required checks complete"}
          </p>
        </div>
        <div>
          <small>Files checked</small>
          <b>
            {Object.keys(data.files ?? {}).length}
            <span>
              {" "}
              / {Object.keys(data.files ?? {}).length + data.exclusions.length}
            </span>
          </b>
          <p>
            {data.assessment
              ? Object.keys(data.assessment.formats).length + " formats"
              : Object.keys(data.languages).join(", ")}{" "}
            · {data.exclusions.length} skipped
          </p>
        </div>
      </div>
      <div className="box">
        <ScoreBreakdown
          data={{
            quality,
            assessment: data.assessment,
            ratios: data.ratios,
            incomplete_categories: data.incomplete_categories,
            checks: data.checks,
          }}
        />
        {quality.rules &&
          (quality.rules.minimum_score > 0 ||
            quality.rules.minimum_coverage > 0 ||
            quality.rules.block_severity !== "off") && (
            <p>
              Minimum score {quality.rules.minimum_score} / 100, minimum
              coverage {quality.rules.minimum_coverage}%, severity block{" "}
              {quality.rules.block_severity}.
            </p>
          )}
        <CheckDetails data={data} />
      </div>
      <ReviewAssistant key={id} id={id} name={name} sha={data.sha} />
      <div className="box">
        <div className="row">
          <h2>Findings {page?.total ?? ""}</h2>
          <p>
            {Object.entries(data.counts)
              .map(([k, v]) => v + " " + k)
              .join(" · ")}
          </p>
        </div>
        <div className="filters">
          <label className="search">
            <Search size={16} />
            <input
              placeholder="Search files or rules"
              aria-label="Search findings"
              value={filters.q}
              onChange={(e) => {
                move(0);
                filter({ ...filters, q: e.target.value });
              }}
            />
          </label>
          {(["severity", "status", "category"] as const).map((k) => (
            <select
              aria-label={k}
              key={k}
              value={filters[k]}
              onChange={(e) => {
                move(0);
                filter({ ...filters, [k]: e.target.value });
              }}
            >
              <option value="">
                All{" "}
                {k === "category"
                  ? "categories"
                  : k === "status"
                    ? "statuses"
                    : "severities"}
              </option>
              {(k === "severity"
                ? Object.keys(data.counts)
                : k === "category"
                  ? Object.keys(quality.categories)
                  : ["confirmed", "suspected"]
              ).map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          ))}
        </div>
        {page?.items.map((issue: Data) => (
          <details key={issue.id}>
            <summary>
              <span className={"tag " + issue.severity}>{issue.severity}</span>{" "}
              {issue.description}
              <ChevronDown size={16} />
              <code>
                {issue.path}:{issue.start_line}–{issue.end_line}
              </code>
            </summary>
            <p>
              <strong>
                {issue.status} · {issue.category}
              </strong>{" "}
              · {issue.verification_reason}
            </p>
            <p>{issue.impact}</p>
            <div className="fix">
              <strong>Suggested fix</strong>
              <p>{issue.suggested_fix}</p>
            </div>
            <p>
              Evidence redacted ·{" "}
              {issue.provenance
                .map((p: Data) => p.tool + " " + p.rule)
                .join(", ")}
            </p>
            <a
              className="link"
              target="_blank"
              rel="noopener noreferrer"
              href={
                "https://github.com/" +
                name +
                "/blob/" +
                data.sha +
                "/" +
                issue.path.split("/").map(encodeURIComponent).join("/") +
                "#L" +
                issue.start_line +
                "-L" +
                issue.end_line
              }
            >
              View source on GitHub <ExternalLink size={14} />
            </a>
          </details>
        ))}
        {page?.total === 0 && <p>No matching findings for these checks.</p>}
        {(cursor > 0 || page?.next_cursor) && (
          <div className="row">
            <Button
              variant="secondary"
              disabled={!cursor}
              onClick={() => move(cursor - 25)}
            >
              Previous
            </Button>
            <Button
              disabled={!page?.next_cursor}
              onClick={() => move(page?.next_cursor ?? 0)}
            >
              Next
            </Button>
          </div>
        )}
      </div>
    </>
  );
}
export default function Home() {
  const [user, session] = useState<Data>(),
    [err, error] = useState(""),
    [pulls, setPulls] = useState<Data[]>([]),
    [repos, store] = useState<Data[]>([]),
    [repo, select] = useState<Data>(),
    [runs, history] = useState<Data[]>([]),
    [run, view] = useState<Data>(),
    [settings, configure] = useState(false),
    [serverList, setServerList] = useState<boolean>(),
    [busy, wait] = useState(false),
    [refresh, reload] = useState(0),
    [remove, confirm] = useState(false);
  useEffect(() => {
    request("/auth/session")
      .then((x) => {
        csrf = x.csrf || "";
        session(x);
        const reason = new URLSearchParams(location.search).get("signin");
        if (!x.login && reason) {
          window.history.replaceState(null, "", location.pathname);
          error(
            reason === "unavailable"
              ? "The review service is starting or has reached its free usage limit. Please try again later."
              : "GitHub sign-in expired or was cancelled. Please try again.",
          );
        }
      })
      .catch(() =>
        error(
          "The review service is temporarily unavailable. Please refresh in a moment.",
        ),
      );
  }, []);
  useEffect(() => {
    if (user?.login)
      request("/settings")
        .then((x) => {
          setServerList(x.repository_picker === true);
        })
        .catch((e) => {
          setServerList(false);
          error(e.message);
        });
  }, [user]);
  const rid = repo?.repository_id;
  const pending = repos.find((row) => active(row.latest));
  useEffect(() => {
    if (user?.login && !rid)
      request("/pulls")
        .then((x) => setPulls(x.items))
        .catch((e) => error(e.message));
  }, [user, rid, refresh]);
  useEffect(() => {
    if (!user?.login) return;
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    async function sync() {
      try {
        const rows = await list(
          rid ? "/repositories/" + rid + "/runs" : "/repositories",
        );
        if (!live) return;
        if (rid) {
          history(rows);
          view(
            (prev) => rows.find((x) => x.run_id === prev?.run_id) || rows[0],
          );
        } else {
          store(rows);
          if (!rows.some((row) => active(row.latest)))
            error((prev) =>
              prev.startsWith("Wait for your active review") ? "" : prev,
            );
        }
        if (rows.some((x) => active(rid ? x : x.latest)))
          timer = setTimeout(sync, 1500);
      } catch (e) {
        if (live) error((e as Error).message);
      }
    }
    sync();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [user, rid, refresh]);
  if (!user?.login)
    return (
      <Landing
        error={err}
        loading={!user}
        login={() => {
          if (user?.configured) location.assign(api + "/auth/github");
          else error("GitHub sign-in is being set up. Please try again later.");
        }}
      />
    );
  function open(row?: Data) {
    select(row);
    view(undefined);
    history([]);
    configure(false);
    confirm(false);
    error("");
    reload((x) => x + 1);
  }
  async function act(fn: () => Promise<void>) {
    wait(true);
    error("");
    try {
      await fn();
      reload((x) => x + 1);
    } catch (e) {
      const message = (e as Error).message;
      if (message.startsWith("Wait for your active review")) {
        open();
      }
      error(message);
    } finally {
      wait(false);
    }
  }
  async function start(row: Data) {
    const r = await request(
      "/repositories/" + row.repository_id + "/runs",
      "POST",
      {
        snapshot_id: row.snapshot_id,
      },
      crypto.randomUUID(),
    );
    view(r);
  }
  return (
    <main className="workspace">
      <header>
        <button onClick={() => open()}>
          <Logo />
        </button>
        <div className="row">
          <span className="username">@{user.login}</span>
          <Button
            variant="ghost"
            aria-label="Settings"
            onClick={() => {
              open();
              configure(true);
            }}
          >
            <Settings size={18} />
          </Button>
          <Button
            variant="secondary"
            aria-label="Sign out"
            onClick={() =>
              act(async () => {
                await request("/auth/logout", "POST");
                location.reload();
              })
            }
          >
            <LogOut size={16} />
            Sign out
          </Button>
        </div>
      </header>
      <div className="wrap">
        {(repo || settings) && (
          <button className="link mb-5" onClick={() => open()}>
            <ArrowLeft size={16} />
            Repositories
          </button>
        )}
        <div className="row heading">
          <h1>{settings ? "Settings" : repo?.name || "Repositories"}</h1>
          {repo && (
            <Button
              disabled={busy || runs.some(active)}
              onClick={() =>
                act(() =>
                  start({
                    ...repo,
                    snapshot_id: run?.snapshot_id || repo.snapshot_id,
                  }),
                )
              }
            >
              <Plus size={17} />
              Review again
            </Button>
          )}
        </div>
        {err && (
          <div className="notice" role="alert">
            {err}
          </div>
        )}
        {settings ? (
          <SettingsPanel done={() => open()} />
        ) : !repo ? (
          <>
            {pending && (
              <div className="notice" role="status">
                A review is running. You can start another when it finishes.{" "}
                <button className="link" onClick={() => open(pending)}>
                  View {pending.name}
                </button>
              </div>
            )}
            <RepositoryPicker
              pending={!!pending}
              login={user.login}
              serverList={serverList}
              busy={busy}
              onChange={() => {
                error("");
              }}
              submit={(url, ref) =>
                act(async () => {
                  const row = await request("/repositories", "POST", {
                    url,
                    ref,
                  });
                  open(row);
                  await start(row);
                })
              }
            />
            <div className="box">
              {pulls.length > 0 && (
                <>
                  <h2>Open pull requests</h2>
                  {pulls.map((p) => (
                    <button
                      className="repo"
                      key={p.name + p.number}
                      disabled={busy || !!pending}
                      onClick={() =>
                        act(async () => {
                          const row = await request("/repositories", "POST", {
                            url: "https://github.com/" + p.name,
                            ref: p.sha,
                          });
                          open(row);
                          await start(row);
                        })
                      }
                    >
                      Review {p.name} #{p.number}{" "}
                      <code>{p.sha.slice(0, 8)}</code>
                    </button>
                  ))}
                </>
              )}
              <h2>Review history</h2>
              {!repos.length && (
                <div className="empty">
                  <BookOpen size={32} />
                  <h2>No repositories yet</h2>
                  <p>
                    Select a repository or paste a GitHub URL to start your
                    first review.
                  </p>
                </div>
              )}
              {repos.map((r) => (
                <button
                  key={r.repository_id}
                  className="repo"
                  onClick={() => open(r)}
                >
                  <GitBranch size={18} />
                  <div>
                    <strong>{r.name}</strong>
                    <code>
                      {r.ref} · {r.sha.slice(0, 8)}
                    </code>
                  </div>
                  <span>{r.latest?.state || "Imported"}</span>
                  <strong>{r.latest?.score ?? "—"}</strong>
                  <ArrowRight size={16} />
                </button>
              ))}
            </div>
            <p className="foot">
              <ShieldCheck size={16} /> Static checks run on the review server.
              No code is sent to a model provider.
            </p>
          </>
        ) : (
          <>
            <div className="row mb-6">
              <code>
                {run?.ref || repo.ref} · {(run?.sha || repo.sha).slice(0, 8)}
              </code>
              {runs.length > 0 && (
                <select
                  aria-label="Analysis history"
                  value={run?.run_id ?? ""}
                  onChange={(e) =>
                    view(runs.find((r) => r.run_id === e.target.value))
                  }
                >
                  {runs.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {date(r.created)} · {r.sha.slice(0, 8)} · {r.state}
                    </option>
                  ))}
                </select>
              )}
            </div>
            {active(run) && run && (
              <div className="box" aria-live="polite">
                <div className="row">
                  <h2>{run.stage || "Queueing review"}</h2>
                  <Button
                    disabled={busy}
                    variant="secondary"
                    onClick={() =>
                      act(async () => {
                        await request(
                          "/runs/" + run.run_id + "/cancel",
                          "POST",
                        );
                      })
                    }
                  >
                    Cancel review
                  </Button>
                </div>
                <progress
                  max={run.total || 1}
                  value={run.total ? run.completed : undefined}
                />
                <p>
                  {run.completed || 0} {run.total ? "of " + run.total : ""}{" "}
                  files · {run.state}
                </p>
              </div>
            )}
            {run && ["completed", "partial"].includes(run.state) && (
              <Report id={run.run_id} key={run.run_id} name={repo.name} />
            )}
            {run && ["cancelled", "failed"].includes(run.state) && (
              <div className="box">
                <h2>{run.stage}</h2>
                <p role="alert">{run.error}</p>
                {run.state === "failed" && run.completed > 0 && (
                  <p>Files processed before failure: {run.completed}</p>
                )}
              </div>
            )}
            {remove ? (
              <div className="box">
                <p>
                  Remove this repository and all its reviews from CodeVerdict?
                  Copies may remain in up to seven daily backups.
                  GitHub stays unchanged.
                </p>
                <div className="row">
                  <Button variant="secondary" onClick={() => confirm(false)}>
                    Keep repository
                  </Button>
                  <Button
                    variant="danger"
                    disabled={busy}
                    onClick={() =>
                      act(async () => {
                        await request("/repositories/" + rid, "DELETE");
                        store((rows) =>
                          rows.filter((x) => x.repository_id !== rid),
                        );
                        open();
                      })
                    }
                  >
                    Delete reviews
                  </Button>
                </div>
              </div>
            ) : (
              <Button variant="ghost" onClick={() => confirm(true)}>
                <Trash2 size={16} />
                Remove repository
              </Button>
            )}
          </>
        )}
      </div>
    </main>
  );
}
