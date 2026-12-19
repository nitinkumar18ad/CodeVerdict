import { useState } from "react";
import {
  ArrowDownWideNarrow,
  ChevronDown,
  CircleCheck,
  CircleMinus,
} from "lucide-react";

type Category = {
  score: number | null;
  confirmed: number;
  weight: number;
  eligible_lines?: number;
  penalty_points: number;
};

type Assessment = {
  modules: number;
  local_imports: number;
  cyclic_modules: string[];
  documented_functions: number;
  public_functions: number;
  test_files: string[];
  untested_modules?: string[];
  readme?: Record<string, boolean>;
};

type Report = {
  quality: { categories: Record<string, Category> };
  ratios?: Record<string, { met: number; total: number }>;
  assessment?: Assessment;
  incomplete_categories?: string[];
  checks: Array<{ path: string; tool: string; status: string }>;
};

const notes: Record<string, string> = {
  security:
    "Gitleaks checks for potential secrets. Unresolved alerts prevent a security score.",
  reliability:
    "Checks include unreachable code, repeated keys, invalid configuration and duplicate element IDs.",
  maintainability:
    "Checks include functions above the complexity threshold, CSS overrides and floating container tags.",
  performance:
    "Static patterns include nested loops, repeated requests, render work and broad SQL reads. Confirm their cost with profiling.",
  architecture:
    "Local imports are checked for cycles, high coupling and crowded root folders. Aliases and dynamic paths may be unresolved.",
  readability:
    "Checks include long functions, placeholder names, duplicate function bodies and missing image descriptions.",
  testing:
    "The score is the percentage of production modules with a matching test file or a direct import from a test. Tests were not executed. Runtime line coverage is unknown.",
  documentation:
    "README checks and public function documentation each contribute half the score when public functions are detected. Otherwise the README determines the score.",
};

function quantity(value: number, label: string) {
  return `${value.toLocaleString("en-US")} ${label}${value === 1 ? "" : "s"}`;
}
function description(name: string, category: Category, data: Report) {
  const evidence = data.assessment;
  if (category.score == null) {
    if (
      name === "security" &&
      data.checks.some((c) => c.tool === "gitleaks" && c.status !== "ok")
    )
      return "Secret scanning was incomplete";
    if (data.incomplete_categories?.includes(name))
      return "Required checks were incomplete";
    if (!evidence) return "This review did not measure this category";
    if (name === "testing" || name === "documentation")
      return "Requires a complete source inventory";
    return "Insufficient verified evidence";
  }
  const ratio = data.ratios?.[name];
  if (name === "testing" && ratio)
    return `${ratio.met} of ${quantity(ratio.total, "module")} matched to tests`;
  if (name === "documentation" && evidence?.readme) {
    const met = Object.values(evidence.readme).filter(Boolean).length;
    if (!evidence.public_functions) return `${met}/4 README checks passed`;
    return `${met}/4 README checks · ${evidence.documented_functions}/${evidence.public_functions} public functions documented`;
  }
  if (name === "architecture" && evidence)
    return `${quantity(evidence.local_imports, "local import")} · ${quantity(evidence.cyclic_modules.length, "module")} in cycles`;
  const findings =
    category.confirmed === 1
      ? "1 confirmed finding"
      : `${category.confirmed} confirmed findings`;
  return `${findings} · ${quantity(category.eligible_lines ?? 0, "line")} checked`;
}

export function ScoreBreakdown({ data }: { data: Report }) {
  const [lowest, reorder] = useState(false);
  const entries = Object.entries(data.quality.categories);
  if (lowest)
    entries.sort(
      ([, a], [, b]) => (a.score ?? Infinity) - (b.score ?? Infinity),
    );
  const evidence = data.assessment;
  const total = entries.filter(([, c]) => c.score != null).length;
  return (
    <section className="score-section" aria-labelledby="category-title">
      <div className="row">
        <div>
          <h2 id="category-title">Category scores</h2>
          <p>
            {total} of {entries.length} measured. Select a category for details.
          </p>
        </div>
        <button
          className="score-order"
          type="button"
          aria-pressed={lowest}
          onClick={() => reorder(!lowest)}
        >
          <ArrowDownWideNarrow size={16} aria-hidden="true" /> Lowest first
        </button>
      </div>
      <div className="score-grid">
        {entries.map(([name, category]) => {
          const value = category.score;
          const label = name.charAt(0).toUpperCase() + name.slice(1);
          return (
            <details key={name} className="score-detail">
              <summary>
                <span className="score-heading">
                  <span>{label}</span>
                  <strong>{value ?? "Unscored"}</strong>
                  <ChevronDown size={16} aria-hidden="true" />
                </span>
                <span
                  className="score-track"
                  aria-hidden="true"
                  data-level={
                    value == null ? "missing" : value < 60 ? "low" : "normal"
                  }
                >
                  {value != null && <span style={{ width: value + "%" }} />}
                </span>
                <span className="score-facts">
                  {description(name, category, data)}
                </span>
              </summary>
              <div className="score-evidence">
                <p>
                  {category.weight}% of total weight
                  {value != null && !data.ratios?.[name]
                    ? ` · ${quantity(category.penalty_points, "penalty point")}`
                    : ""}
                </p>
                {evidence && <p>{notes[name]}</p>}
                {name === "testing" && evidence?.untested_modules && (
                  <>
                    <p>
                      {quantity(evidence.test_files.length, "test file")}{" "}
                      detected.{" "}
                      {quantity(evidence.untested_modules.length, "module")}{" "}
                      without a match.
                    </p>
                    {evidence.untested_modules.length > 0 && (
                      <ul
                        tabIndex={0}
                        aria-label="Modules without matching tests"
                      >
                        {evidence.untested_modules.map((path) => (
                          <li key={path}>{path}</li>
                        ))}
                      </ul>
                    )}
                  </>
                )}
                {name === "documentation" &&
                  evidence?.readme &&
                  Object.entries(evidence.readme).map(([item, met]) => (
                    <p key={item} className="doc-check">
                      {met ? (
                        <CircleCheck size={15} aria-hidden="true" />
                      ) : (
                        <CircleMinus size={15} aria-hidden="true" />
                      )}
                      {item} · {met ? "Found" : "Missing"}
                    </p>
                  ))}
                {name === "architecture" &&
                  evidence?.cyclic_modules.map((path) => (
                    <p key={path}>{path}</p>
                  ))}
              </div>
            </details>
          );
        })}
      </div>
    </section>
  );
}
