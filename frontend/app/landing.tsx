import {
  ArrowRight,
  ScanLine,
  GitBranch,
  FileCheck2,
  ChevronRight,
} from "lucide-react";
import { Button } from "../components/ui/button";
export function Logo() {
  return (
    <div className="logo">
      <svg width="33" height="33" viewBox="0 0 36 36" fill="none">
        <rect width="36" height="36" rx="10" fill="#2357ed" />
        <g
          stroke="white"
          strokeWidth="2.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M13 9 5 18l8 9M23 9l8 9-8 9M13 18l3 3 7-8" />
        </g>
      </svg>
      <div>
        Code<span>Verdict</span>
      </div>
    </div>
  );
}
function Github() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor">
      <path d="M12 .5a11.8 11.8 0 0 0-3.73 23c.59.11.8-.26.8-.57v-2.22c-3.29.72-3.98-1.39-3.98-1.39-.54-1.37-1.31-1.73-1.31-1.73-1.08-.74.08-.72.08-.72 1.19.08 1.81 1.22 1.81 1.22 1.06 1.81 2.77 1.29 3.45.99.1-.77.41-1.29.75-1.59-2.63-.3-5.39-1.32-5.39-5.85 0-1.29.46-2.35 1.22-3.18-.12-.3-.53-1.51.12-3.14 0 0 .99-.32 3.25 1.22a11.2 11.2 0 0 1 5.92 0c2.26-1.54 3.25-1.22 3.25-1.22.65 1.63.24 2.84.12 3.14.76.83 1.22 1.89 1.22 3.18 0 4.54-2.77 5.55-5.4 5.84.43.37.8 1.09.8 2.2v3.26c0 .32.21.69.81.57A11.8 11.8 0 0 0 12 .5" />
    </svg>
  );
}
function Artwork() {
  return (
    <svg aria-hidden="true" viewBox="0 0 560 480" className="art">
      <defs>
        <pattern id="dots" width="16" height="16" patternUnits="userSpaceOnUse">
          <circle cx="1" cy="1" r="1.05" fill="#bed0fb" />
        </pattern>
        <linearGradient id="blue" x2="1" y2="1">
          <stop stopColor="#7398ff" />
          <stop offset=".55" stopColor="#255eff" />
          <stop offset="1" stopColor="#1238bc" />
        </linearGradient>
        <linearGradient id="glass" x2=".95" y2="1">
          <stop stopColor="#fff" stopOpacity=".93" />
          <stop offset=".65" stopColor="#d5e5ff" stopOpacity=".73" />
          <stop offset="1" stopColor="#91acfd" stopOpacity=".87" />
        </linearGradient>
        <linearGradient id="metal" x2=".7" y2=".85">
          <stop stopColor="#f5fbff" />
          <stop offset=".3" stopColor="#b9caff" />
          <stop offset=".56" stopColor="#fff" />
          <stop offset="1" stopColor="#627bf6" />
        </linearGradient>
        <filter id="shadow" x="-50%" y="-50%" width="210%" height="210%">
          <feDropShadow
            dx="2"
            dy="16"
            stdDeviation="13"
            floodColor="#1938a9"
            floodOpacity=".21"
          />
        </filter>
      </defs>
      <rect width="560" height="480" fill="url(#dots)" />
      <g stroke="#b5cbff" fill="none">
        <circle cx="282" cy="228" r="205" strokeDasharray="5 7" />
        <path d="M12 166h530M92 40v380M466 70v380" strokeDasharray="4 6" />
      </g>
      <g transform="translate(81 73) rotate(-10 166 151)" filter="url(#shadow)">
        <rect
          x="28"
          y="29"
          width="325"
          height="293"
          rx="22"
          fill="#b2c8ff"
          stroke="#7d9ef6"
        />
        <rect
          x="14"
          y="14"
          width="325"
          height="293"
          rx="22"
          fill="#e7efff"
          stroke="#88a5fb"
        />
        <rect
          width="325"
          height="293"
          rx="22"
          fill="url(#blue)"
          stroke="#3b64de"
        />
        <path d="M0 48h325" stroke="white" opacity=".35" />
        {[25, 43, 61].map((x) => (
          <circle key={x} cx={x} cy="25" r="5" fill="#fff" opacity=".86" />
        ))}
        {[
          [60, 93],
          [34, 54, 88],
          [80, 41],
          [42, 62, 42],
          [38, 100],
          [82, 50],
          [48, 53, 74],
          [35, 61],
          [64],
        ].map((a, i) => (
          <g key={i} transform={"translate(0 " + (76 + i * 23) + ")"}>
            <text
              x="19"
              y="4"
              fontFamily="monospace"
              fontSize="12"
              fill="#c0d7ff"
            >
              {i + 1}
            </text>
            {a.map((w, j) => (
              <rect
                key={j}
                x={
                  48 +
                  (i % 4) * 12 +
                  a.slice(0, j).reduce((s, x) => s + x + 9, 0)
                }
                y="-4"
                width={w}
                height="8"
                rx="4"
                fill={["#f5faff", "#8dbdff", "#63e4e7"][(i + j) % 3]}
              />
            ))}
          </g>
        ))}
      </g>
      <g filter="url(#shadow)" transform="translate(342 261)">
        <path
          d="M70 75l93 93"
          stroke="#122c92"
          strokeWidth="41"
          strokeLinecap="round"
        />
        <path
          d="M70 70l93 93"
          stroke="url(#blue)"
          strokeWidth="40"
          strokeLinecap="round"
        />
        <path
          d="M96 87l71 71"
          stroke="#8eb1ff"
          strokeWidth="6"
          strokeLinecap="round"
        />
        <circle cy="6" r="112" fill="#2847b6" />
        <circle r="110" fill="url(#metal)" stroke="#adc5ff" strokeWidth="2" />
        <circle r="94" fill="url(#glass)" stroke="#536fc9" strokeWidth="3" />
        <circle r="90" fill="none" stroke="#fff" strokeWidth="3" />
        <path
          d="M-74-22Q-60-65-19-75"
          stroke="#fff"
          strokeOpacity=".86"
          strokeLinecap="round"
          strokeWidth="7"
          fill="none"
        />
        <path
          d="M-43 0l29 30 58-64"
          fill="none"
          stroke="#154ee8"
          strokeWidth="17"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </g>
      {[
        [70, 315],
        [465, 96],
        [186, 38],
      ].map(([x, y]) => (
        <path
          key={x}
          transform={"translate(" + x + " " + y + ")"}
          fill="#4070ff"
          d="M0-17Q2-2 17 0Q-2 2 0 17Q-2-2 0-17"
        />
      ))}
    </svg>
  );
}
export function Landing({
  login,
  loading,
  error,
}: {
  login: () => void;
  loading: boolean;
  error: string;
}) {
  return (
    <main className="landing">
      <header>
        <Logo />
        <Button variant="secondary" disabled={loading} onClick={login}>
          <Github />
          Sign in
        </Button>
      </header>
      <section className="hero">
        <div>
          <div className="kicker">
            <GitBranch size={15} /> GITHUB CODE REVIEW
          </div>
          <h1>
            Know what to fix
            <br />
            <em>before you merge.</em>
          </h1>
          <p>
            Review a public repository for code quality issues. See the exact
            lines, understand the impact and get a suggested fix.
          </p>
          <div className="flex gap-4 flex-wrap items-center">
            <Button
              className="h-12 px-5 text-base"
              disabled={loading}
              onClick={login}
            >
              <Github />
              Continue with GitHub
              <ArrowRight size={17} />
            </Button>
            <a href="#process" className="link">
              How it works <ChevronRight size={16} />
            </a>
          </div>
          {error && (
            <div role="alert" className="notice">
              {error}
            </div>
          )}
        </div>
        <Artwork />
      </section>
      <section id="process">
        {[
          [
            GitBranch,
            "Pin a revision",
            "Choose a branch or commit. Every review stays linked to its original source.",
          ],
          [
            ScanLine,
            "Run the checks",
            "Scan Python, JavaScript and TypeScript in isolated containers.",
          ],
          [
            FileCheck2,
            "Review the evidence",
            "Filter findings by severity and see how each check affects your score.",
          ],
        ].map(([Icon, title, copy], i) => {
          const Mark = Icon as typeof GitBranch;
          return (
            <article key={i}>
              <Mark size={24} />
              <h2>{String(title)}</h2>
              <p>{String(copy)}</p>
            </article>
          );
        })}
      </section>
    </main>
  );
}
