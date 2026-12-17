import { test, expect } from "@playwright/test";
test("GitHub callback, review, filter, history, settings and deletion", async ({
  page,
}) => {
  await page.route("https://github.com/login/oauth/authorize**", (route) => {
    const url = new URL(route.request().url());
    return route.fulfill({
      status: 302,
      headers: {
        location:
          "http://127.0.0.1:3000/api/v1/auth/github/callback?code=42&state=" +
          url.searchParams.get("state"),
      },
    });
  });
  const session = page.waitForResponse((r) =>
    r.url().endsWith("/auth/session"),
  );
  await page.goto("/");
  await session;
  await page.screenshot({ path: "test-results/landing.png", fullPage: true });
  await page.getByText("Continue with GitHub").click();
  await expect(
    page.getByRole("heading", { name: "Repositories", exact: true }),
  ).toBeVisible({ timeout: 10000 });
  await page
    .getByPlaceholder("https://github.com/owner/repository")
    .fill("https://github.com/owner/demo");
  await page.getByText("Start review").click();
  await expect(page.getByText("Quality score")).toBeVisible({ timeout: 12000 });
  await page.getByText("Unused import", { exact: false }).first().click();
  await expect(page.getByText("Suggested fix")).toBeVisible();
  await page.screenshot({ path: "test-results/report.png", fullPage: true });
  await page.getByLabel("severity").selectOption("high");
  await expect(page.getByText(/No matching/)).toBeVisible();
  await page.getByRole("button", { name: "Repositories", exact: true }).click();
  await page.getByRole("button", { name: /owner\/demo/ }).click();
  await expect(page.getByText("Quality score")).toBeVisible();
  await page.getByLabel("Settings").click();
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
