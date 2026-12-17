const { Linter } = require("eslint");
const fs = require("node:fs");
const ext = process.argv[2];
const ts = ext === "ts" || ext === "tsx";
const source = fs.readFileSync(0, "utf8");
const messages = new Linter().verify(source, {
  files: ["**/*.{js,jsx,ts,tsx}"],
  languageOptions: {
    ...(ts ? { parser: require("@typescript-eslint/parser") } : {}),
    parserOptions: { ecmaFeatures: { jsx: true }, project: false },
  },
  linterOptions: { noInlineConfig: true },
  rules: {
    "no-dupe-keys": "error",
    "no-unreachable": "error",
    "no-constant-condition": "error",
    "no-debugger": "error",
    complexity: ["warn", 0],
  },
}, { filename: "input." + ext, allowInlineConfig: false });
if (messages.some(m => m.fatal || !m.ruleId)) process.exit(2);
const rows = messages.map(m => {
  const value = m.ruleId === "complexity"
    ? Number(m.message.match(/complexity of (\d+)\./)?.[1]) : null;
  if (m.ruleId === "complexity" && !Number.isInteger(value)) process.exit(2);
  return [m.ruleId, m.line, m.endLine || m.line, value];
});
process.stdout.write(JSON.stringify(rows));
