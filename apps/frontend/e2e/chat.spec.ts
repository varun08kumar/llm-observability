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

test("an uploaded picture appears in the chat", async ({ page }) => {
  await register(page);
  await page.getByLabel("Picture file").setInputFiles({
    name: "dot.png",
    mimeType: "image/png",
    buffer: Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhWpRkAAAAABJRU5ErkJggg==",
      "base64",
    ),
  });

  await expect(page.getByRole("img", { name: "Uploaded picture" })).toBeVisible();
  await expect(page.getByText("Picture added. Ask me about it.")).toBeVisible();
});
