import { expect, test } from "@playwright/test";
import { register } from "./helpers";

const summary = {
  total_requests: 1200, total_errors: 30, conversations: 4, avg_latency_ms: 800, p95_latency_ms: 2000,
  p99_latency_ms: 3000, total_tokens: 45000, error_rate: 0.025, requests_per_second: 0.1,
};

test.beforeEach(async ({ page }) => {
  await page.route("**/api/metrics/dashboard**", (route) =>
    route.fulfill({
      json: { window: "24h", summary, latency: { summary: {}, series: [] }, throughput: [], errors: [], providers: [], models: [] },
    }),
  );
  await register(page);
  await page.goto("/dashboard");
});

test("shows requests, errors and tokens", async ({ page }) => {
  await expect(page.getByText("1.2k", { exact: true })).toBeVisible();
  await expect(page.getByText("2.50%")).toBeVisible();
  await expect(page.getByText("45.0k")).toBeVisible();
});

test("the time range is kept in the URL", async ({ page }) => {
  await page.getByRole("button", { name: "7d" }).click();
  await expect(page).toHaveURL(/window=7d/);
  await page.reload();
  await expect(page.getByRole("button", { name: "7d" })).toHaveAttribute("aria-pressed", "true");
});

for (const width of [1280, 800]) {
  test(`the floating buttons do not cover the time filters at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 720 });
    // The click fails if another element would receive it.
    for (const name of ["7d", "30d"]) {
      const button = page.getByRole("button", { name, exact: true });
      await button.click({ timeout: 3000 });
      await expect(button).toHaveAttribute("aria-pressed", "true");
    }
  });
}
