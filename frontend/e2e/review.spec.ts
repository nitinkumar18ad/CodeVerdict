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
