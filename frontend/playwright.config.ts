import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  timeout: 45000,
  use: {
    baseURL: "http://127.0.0.1:3000",
    launchOptions: { executablePath: process.env.TEST_CHROMIUM },
  },
  webServer: [
    {
      command: process.env.TEST_PYTHON
        ? '"' + process.env.TEST_PYTHON + '" tests/browser_server.py'
        : "python tests/browser_server.py",
      cwd: "..",
      url: "http://127.0.0.1:8000/api/v1/health",
      timeout: 60000,
    },
    { command: "npm run start", url: "http://127.0.0.1:3000", timeout: 60000 },
  ],
});
