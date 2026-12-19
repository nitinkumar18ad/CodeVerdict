import { test, expect } from "@playwright/test";
test("GitHub callback, review, filter, history, settings and deletion", async ({
  page,
}) => {
  const session = page.waitForResponse((r) =>
    r.url().endsWith("/auth/session"),
  );
  await page.goto("/");
  await session;
  await page.screenshot({ path: "test-results/landing.png", fullPage: true });
  const callback = page.waitForResponse((r) =>
    r.url().includes("/api/v1/auth/github/callback?"),
  );
  await page.getByText("Continue with GitHub").click();
  expect((await callback).status()).toBe(303);
  await expect(
    page.getByRole("heading", { name: "Repositories", exact: true }),
  ).toBeVisible({ timeout: 10000 });
  await page
    .getByPlaceholder("https://github.com/owner/repository")
    .fill("https://github.com/owner/demo");
  await page.getByText("Start review").click();
  await expect(page.getByText("Quality score")).toBeVisible({ timeout: 12000 });
  await page.getByText("Unused import", { exact: false }).first().click();
  await expect(page.getByText("Suggested fix", { exact: true })).toBeVisible();
  await page.screenshot({ path: "test-results/report.png", fullPage: true });
  await page.getByLabel("Review question").fill("What should I fix first?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByRole("link", { name: "app.py:1-1" })).toHaveAttribute(
    "href",
    /app.py#L1-L1$/,
  );
  await page.getByLabel("severity").selectOption("high");
  await expect(page.getByText(/No matching/)).toBeVisible();
  await page.getByRole("button", { name: "Repositories", exact: true }).click();
  await page.getByRole("button", { name: /owner\/demo/ }).click();
  await expect(page.getByText("Quality score")).toBeVisible();
  await page.getByLabel("Settings").click();
  await expect(page.getByText("Save settings")).toBeEnabled();
  await page.getByLabel("Minimum score").fill("80");
  await page.getByText("Save settings").click();
  await page.getByRole("button", { name: /owner\/demo/ }).click();
  await page.getByText("Remove repository").click();
  await page.getByText("Delete reviews").click();
  await expect(page.getByText("No repositories yet")).toBeVisible();
  await page.getByLabel("Sign out").click();
  await expect(page.getByText("Continue with GitHub")).toBeVisible();
});
test("mobile landing fits", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  await expect(page.getByText("Continue with GitHub")).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
});

test("Reviews only submit a snapshot to the static scanner", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByText("Continue with GitHub").click();
  await page
    .getByPlaceholder("https://github.com/owner/repository")
    .fill("https://github.com/owner/demo");
  const submitted = page.waitForRequest(
    (r) => r.method() === "POST" && r.url().endsWith("/runs"),
  );
  await page.getByText("Start review").click();
  expect(Object.keys((await submitted).postDataJSON())).toEqual([
    "snapshot_id",
  ]);
  await expect(page.getByText("Quality score")).toBeVisible({ timeout: 10000 });
});

test("Repository picker fills URL, clears stale branches and explains website URLs", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByText("Continue with GitHub").click();
  const picker = page.getByRole("combobox", {
    name: /Your public repositories/,
  });
  const url = page.getByLabel("GitHub repository URL");
  await picker.click();
  await expect(page.getByRole("option")).toHaveCount(2);
  await picker.fill("eco");
  await picker.press("Enter");
  await expect(url).toHaveValue("https://github.com/test-user/second");
  await page.getByLabel("Branch or SHA").fill("feature");
  await picker.click();
  await page.getByRole("option", { name: /example/ }).click();
  await expect(url).toHaveValue("https://github.com/test-user/example");
  await expect(page.getByLabel("Branch or SHA")).toHaveValue("");
  await url.fill("https://example.org/");
  await page.getByText("Start review").click();
  await expect(page.getByText(/Deployed website URLs/)).toBeVisible();
  await page.getByText("Use test-user/example").click();
  await expect(url).toHaveValue("https://github.com/test-user/example");
  await page.setViewportSize({ width: 375, height: 812 });
  await picker.click();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
  await picker.press("Escape");
  await page.getByText("Start review").click();
  await expect(page.getByText("Quality score")).toBeVisible({ timeout: 10000 });
});

test("A running review blocks duplicate starts until the next completed poll", async ({
  page,
}) => {
  let running = true;
  await page.route("**/api/v1/repositories?**", async (route) => {
    await route.fulfill({
      json: {
        items: [
          {
            name: "test-user/example",
            sha: "abcdef12",
            ref: "main",
            repository_id: "demo",
            latest: { state: running ? "running" : "completed" },
          },
        ],
        next_cursor: null,
      },
    });
  });
  await page.goto("/");
  await page.getByText("Continue with GitHub").click();
  const start = page.getByRole("button", { name: "Start review" });
  await expect(page.getByText(/A review is running/)).toBeVisible();
  await expect(start).toBeDisabled();
  running = false;
  await expect(start).toBeEnabled({ timeout: 10000 });
  await expect(page.getByText(/A review is running/)).toHaveCount(0);
});

test("Shows partial scan coverage and pages through large exclusion lists", async ({
  page,
}) => {
  await page.route("**/runs/*/report", async (route) => {
    const result = await route.fetch();
    const data = await result.json();
    data.size_limits = {
      oversized: 1,
      file_limit: 1,
      byte_limit: 0,
      incomplete_tree: true,
    };
    data.exclusions = [
      ...Array.from({ length: 120 }, (_, i) => ({
        path: `asset-${i}.png`,
        reason: "unsupported",
      })),
      { path: "huge.ts", reason: "oversized" },
      { path: "extra.py", reason: "review file limit" },
    ];
    await route.fulfill({ json: data });
  });
  await page.goto("/");
  await page.getByText("Continue with GitHub").click();
  await page
    .getByLabel("GitHub repository URL")
    .fill("https://github.com/owner/demo");
  await page.getByText("Start review").click();
  await expect(page.getByText("Partial review", { exact: true })).toBeVisible({
    timeout: 12000,
  });
  await expect(
    page.getByText(/Checks ran on 1 file.*skipped 2 files.*Some folders/),
  ).toBeVisible();
  await page.getByText(/^Checks and exclusions/).click();
  await expect(page.getByText(/huge.ts/)).toBeVisible();
  await expect(page.getByText(/extra.py/)).toBeVisible();
  await expect(page.getByText(/asset-119.png/)).toHaveCount(0);
  await page.getByLabel("Show skipped files only").check();
  await expect(page.getByText(/app.py.*gitleaks/)).toHaveCount(0);
  await page.getByText("Next entries").click();
  await expect(page.getByText(/asset-119.png/)).toBeVisible();
  await page.getByText("Previous entries").click();
  await expect(page.getByText(/huge.ts/)).toBeVisible();
});

test("Category evidence is keyboard accessible and distinct from unscored results", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByText("Continue with GitHub").click();
  await page
    .getByLabel("GitHub repository URL")
    .fill("https://github.com/owner/demo");
  await page.getByText("Start review").click();
  await expect(page.getByText(/8 of 8 measured/)).toBeVisible({
    timeout: 15000,
  });
  const scores = page.getByRole("region", { name: "Category scores" });
  await expect(scores.locator("summary")).toHaveCount(8);
  await expect(scores.getByText("Unscored")).toHaveCount(0);
  await scores.getByRole("button", { name: "Lowest first" }).click();
  const testing = scores.locator("summary").first();
  await expect(testing).toContainText("Testing");
  await expect(testing.locator("strong")).toHaveText("0");
  await testing.focus();
  await page.keyboard.press("Enter");
  await expect(
    scores.getByLabel("Modules without matching tests"),
  ).toContainText("app.py");
  await expect(
    scores.getByText(/Runtime line coverage is unknown/),
  ).toBeVisible();
  await scores.getByText("Documentation", { exact: true }).click();
  await expect(scores.getByText(/How to test.*Missing/)).toBeVisible();
  for (const width of [1280, 375]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(scores).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
    await scores.screenshot({
      path: "test-results/categories-" + width + ".png",
    });
  }
});
