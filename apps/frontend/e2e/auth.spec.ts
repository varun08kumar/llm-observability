import { expect, test } from "@playwright/test";
import { logIn, newAccount, register } from "./helpers";

test("a visitor without a session is sent to the login page", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login$/);
});

test("sign up, then log in from a fresh browser", async ({ page, browser }) => {
  const account = await register(page);
  const other = await browser.newPage();
  await logIn(other, account);
  await expect(other.getByRole("textbox", { name: /^Message Chat Bot/ })).toBeVisible();
  await other.close();
});

test("a wrong password shows an error and stays on the login page", async ({ page }) => {
  await logIn(page, newAccount());
  await expect(page.getByText("Incorrect email or password")).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);
});

test("repeated wrong passwords are blocked for that account only", async ({ page, request }) => {
  const account = newAccount();
  for (let attempt = 0; attempt < 10; attempt++) {
    await request.post("/api/auth/login", { data: account });
  }
  await logIn(page, account);
  await expect(page.getByText("Too many attempts")).toBeVisible();

  const unaffected = await request.post("/api/auth/login", { data: newAccount() });
  expect(unaffected.status()).toBe(401);
});

test("20 users can sign up and log in at the same time", async ({ browser }) => {
  test.setTimeout(120_000);
  await Promise.all(
    Array.from({ length: 20 }, async () => {
      const context = await browser.newContext();
      await register(await context.newPage());
      await context.close();
    }),
  );
});
