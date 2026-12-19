"use client";

import { useEffect, useState, useRef } from "react";
import {
  ArrowRight,
  Check,
  ChevronDown,
  RefreshCw,
  Search,
} from "lucide-react";
import { Button } from "../components/ui/button";

type Repo = { name: string; default_branch: string; homepage: string | null };
type Props = {
  login: string;
  serverList: boolean | undefined;
  busy: boolean;
  pending: boolean;
  onChange: () => void;
  submit: (url: string, ref: string | null) => void;
};

function parseRepository(value: string) {
  const match = value
    .trim()
    .match(
      /^(?:https:\/\/(?:www\.)?github\.com\/)?([a-z0-9-]{1,39})\/([\w.-]{1,104})\/?(?:[?#].*)?$/i,
    );
  if (!match) return "";
  const name = match[2].replace(/\.git$/i, "");
  if (!name || name === "." || name === "..") return "";
  return "https://github.com/" + match[1] + "/" + name;
}

function site(value: string) {
  try {
    const url = new URL(value);
    if (url.protocol === "https:" || url.protocol === "http:")
      return url.host + url.pathname.replace(/\/+$/, "");
  } catch {}
  return "";
}

async function readPage(
  login: string,
  page: number,
  server: boolean,
  signal: AbortSignal,
) {
  // A dashboard can be updated while the previous local API is still serving reviews.
  // For that version only, request the public list with no browser or app credentials.
  const endpoint = server
    ? "/api/v1/github/repositories?page=" + page
    : "https://api.github.com/users/" +
      encodeURIComponent(login) +
      "/repos?type=owner&sort=full_name&direction=asc&per_page=100&page=" +
      page;
  const response = await fetch(endpoint, {
    signal,
    credentials: server ? "same-origin" : "omit",
    referrerPolicy: "no-referrer",
    cache: "no-store",
  });
  const data = await response.json();
  if (!response.ok)
    throw Error(
      server && data.message
        ? data.message
        : "Could not load repositories from GitHub.",
    );
  if (server) return data as { items: Repo[]; more: boolean };
  return {
    items: data.filter(
      (r: { private: boolean; owner: { login: string } }) =>
        r.private === false &&
        r.owner.login.toLowerCase() === login.toLowerCase(),
    ) as Repo[],
    more: data.length === 100,
  };
}

export function RepositoryPicker({
  login,
  serverList,
  busy,
  pending,
  onChange,
  submit,
}: Props) {
  const [items, setItems] = useState<Repo[]>([]);
  const [loading, setLoading] = useState(true);
  const [failure, setFailure] = useState("");
  const [version, reload] = useState(0);
  const [open, show] = useState(false);
  const [search, query] = useState("");
  const [index, highlight] = useState(0);
  const [value, setValue] = useState("");
  const [branch, setBranch] = useState("");
  const [invalid, setInvalid] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const picker = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (serverList === undefined) return;
    const controller = new AbortController();
    const signal = controller.signal;
    async function load() {
      setLoading(true);
      setFailure("");
      const all = new Map<string, Repo>();
      for (let page = 1; ; page++) {
        const { items: rows, more } = await readPage(
          login,
          page,
          serverList === true,
          signal,
        );
        if (signal.aborted) return;
        const before = all.size;
        rows.forEach(({ name, default_branch, homepage }) =>
          all.set(name, { name, default_branch, homepage }),
        );
        if (more && before === all.size)
          throw Error("GitHub returned an incomplete list.");
        setItems(Array.from(all.values()));
        if (!more) return;
      }
    }
    load()
      .catch((e) => {
        if (!signal.aborted) setFailure(e.message);
      })
      .finally(() => {
        if (!signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [login, version, serverList]);
  useEffect(() => {
    if (!open) return;
    function outside(e: PointerEvent) {
      if (!picker.current?.contains(e.target as Node)) show(false);
    }
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  const filtered = items.filter((r) =>
    r.name.toLowerCase().includes(search.trim().toLowerCase()),
  );
  const url = parseRepository(value);
  const urlFor = (repo: Repo) =>
    "https://github.com/" + login + "/" + repo.name;
  const selected = items.find(
    (r) => urlFor(r).toLowerCase() === url.toLowerCase(),
  );
  const homepage = invalid && !url ? site(value.trim()) : "";
  const matches = homepage
    ? items.filter((r) => r.homepage && site(r.homepage) === homepage)
    : [];
  const active = Math.min(index, filtered.length - 1);
  useEffect(() => {
    if (open)
      document
        .getElementById("repo-choice-" + active)
        ?.scrollIntoView({ block: "nearest" });
  }, [active, open, search]);
  function change(next: string) {
    if (parseRepository(next).toLowerCase() !== url.toLowerCase())
      setBranch("");
    setValue(next);
    setInvalid(false);
    onChange();
  }
  function choose(repo: Repo) {
    change(urlFor(repo));
    show(false);
    query("");
    highlight(0);
  }
  function expand() {
    query("");
    highlight(0);
    show(true);
  }
  return (
    <form
      className="box import"
      onSubmit={(e) => {
        e.preventDefault();
        if (busy || pending) return;
        if (!url) {
          setInvalid(true);
          input.current?.focus();
          return;
        }
        setValue(url);
        submit(url, branch.trim() || null);
      }}
    >
      <div className="pick-section">
        <div className="row">
          <label htmlFor="repo-picker">
            Your public repositories{" "}
            {items.length > 0 && (
              <span className="pick-count">{items.length}</span>
            )}
          </label>
          <button
            className="link pick-reload"
            type="button"
            disabled={loading || busy}
            onClick={() => reload(version + 1)}
          >
            <RefreshCw size={14} className={loading ? "animate-spin" : ""} />
            Refresh
          </button>
        </div>
        <div
          className="pick-field"
          ref={picker}
          onBlur={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget)) show(false);
          }}
        >
          <Search size={17} aria-hidden="true" />
          <input
            id="repo-picker"
            role="combobox"
            aria-expanded={open}
            aria-autocomplete="list"
            aria-controls="repo-options"
            aria-activedescendant={
              open && active >= 0 ? "repo-choice-" + active : undefined
            }
            autoComplete="off"
            disabled={busy}
            placeholder={
              loading
                ? "Loading repositories…"
                : "Search or select a repository"
            }
            value={open ? search : selected?.name || ""}
            onFocus={expand}
            onClick={() => {
              if (!open) expand();
            }}
            onChange={(e) => {
              query(e.target.value);
              highlight(0);
              show(true);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                show(false);
              }
              if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault();
                if (!open) expand();
                else if (filtered.length)
                  highlight(
                    (active +
                      (e.key === "ArrowDown" ? 1 : -1) +
                      filtered.length) %
                      filtered.length,
                  );
              }
              if (e.key === "Enter") {
                e.preventDefault();
                if (open && filtered[active]) choose(filtered[active]);
                else if (!open) expand();
              }
            }}
          />
          <ChevronDown size={17} aria-hidden="true" />
          {open && (
            <div
              id="repo-options"
              role="listbox"
              aria-label="GitHub repositories"
              className="pick-list"
            >
              {filtered.map((r, i) => (
                <div
                  key={r.name}
                  id={"repo-choice-" + i}
                  role="option"
                  aria-selected={selected?.name === r.name}
                  className={i === active ? "pick-current" : ""}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => choose(r)}
                >
                  <span>{r.name}</span>
                  <small>{r.default_branch}</small>
                  {selected?.name === r.name && <Check size={16} />}
                </div>
              ))}
              {!filtered.length && (
                <p>
                  {loading
                    ? "Loading…"
                    : failure
                      ? "List unavailable. Enter a URL below."
                      : search
                        ? "No matching repositories"
                        : "No public repositories found"}
                </p>
              )}
            </div>
          )}
        </div>
        {failure && (
          <p role="status">{failure} You can still paste a GitHub URL below.</p>
        )}
      </div>
      <label>
        GitHub repository URL
        <input
          ref={input}
          autoComplete="off"
          name="url"
          type="text"
          inputMode="url"
          required
          disabled={busy}
          maxLength={300}
          placeholder="https://github.com/owner/repository"
          value={value}
          aria-invalid={invalid}
          aria-describedby="repo-hint"
          onChange={(e) => change(e.target.value)}
          onBlur={() => setInvalid(!!value.trim() && !url)}
        />
      </label>
      <label>
        Branch or SHA <small className="pick-optional">Optional</small>
        <input
          name="ref"
          value={branch}
          onChange={(e) => setBranch(e.target.value)}
          disabled={busy}
          maxLength={255}
          placeholder={selected?.default_branch || "Default branch"}
        />
      </label>
      <Button disabled={busy || pending}>
        {busy ? "Importing…" : "Start review"}
        <ArrowRight size={16} />
      </Button>
      <div
        id="repo-hint"
        className={invalid ? "pick-hint pick-invalid" : "pick-hint"}
        role={invalid ? "alert" : undefined}
      >
        {invalid
          ? "Use the GitHub source link, such as https://github.com/owner/repository. Deployed website URLs cannot be reviewed."
          : "Select a repository above to fill in its URL, or paste any public GitHub repository link."}
        {matches.map((r) => (
          <button
            type="button"
            className="link"
            key={r.name}
            onClick={() => choose(r)}
          >
            Use {login}/{r.name}
          </button>
        ))}
      </div>
    </form>
  );
}
