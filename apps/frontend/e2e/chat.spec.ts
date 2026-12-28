import { expect, test } from "@playwright/test";
import { mockChatStream, mockProviders, register, send } from "./helpers";

test.beforeEach(async ({ page }) => {
  await mockProviders(page);
});

test("an unavailable saved model falls back to one with a key", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("llmobs.model", "gpt-4o-mini"));
  await register(page);
  await expect(page.getByRole("combobox", { name: "Model" })).toHaveValue("groq/test");
});

test("the reply appears gradually while it streams", async ({ page }) => {
  await mockChatStream(page, { chunks: ["First part. ", "Second part. ", "Last part."], delayMs: 700 });
  await register(page);
  await send(page, "Tell me something");

  await expect(page.getByText("First part.")).toBeVisible();
  await expect(page.getByText("Last part.")).toBeHidden();
  await expect(page.getByRole("button", { name: "Stop generating" })).toBeVisible();
  await expect(page.getByText("Last part.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Send message" })).toBeVisible();
});

test("stop keeps the partial reply", async ({ page }) => {
  await mockChatStream(page, { chunks: ["Partial answer. ", "Never shown."], delayMs: 1500 });
  await register(page);
  await send(page, "Tell me something");

  await expect(page.getByText("Partial answer.")).toBeVisible();
  await page.getByRole("button", { name: "Stop generating" }).click();
  await expect(page.getByRole("button", { name: "Send message" })).toBeVisible();
  await expect(page.getByText("Never shown.")).toBeHidden();
});

test("a provider error is shown to the user", async ({ page }) => {
  await mockChatStream(page, { chunks: [], error: "The model is busy" });
  await register(page);
  await send(page, "Tell me something");
  await expect(page.getByText("The model is busy")).toBeVisible();
});

test("an error can be dismissed", async ({ page }) => {
  await mockChatStream(page, { chunks: [], error: "The model is busy" });
  await register(page);
  await send(page, "Tell me something");

  await page.getByRole("button", { name: "Dismiss error" }).click();

  await expect(page.getByText("The model is busy")).toBeHidden();
  await expect(page.getByRole("button", { name: "Dismiss error" })).toBeHidden();
});

test("a failed first message still shows its conversation in the sidebar", async ({ page }) => {
  // The server saves the conversation before the reply fails.
  let saved = false;
  await page.route("**/api/conversations*", (route) => {
    const now = new Date().toISOString();
    const item = { id: "e2e-conversation", title: "Saved chat", status: "active", created_at: now, updated_at: now };
    return route.fulfill({ json: saved ? [item] : [] });
  });
  await mockChatStream(page, { chunks: [], error: "The model is busy" });
  await register(page);
  await expect(page.getByText("No conversations yet.")).toBeVisible();

  saved = true;
  await send(page, "Tell me something");

  await expect(page.getByRole("button", { name: /^Saved chat/ }).first()).toBeVisible();
});
