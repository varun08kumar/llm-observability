import { randomUUID } from "node:crypto";
import { expect, type Page } from "@playwright/test";

/** A throwaway account. Nothing is stored or shared between runs. */
export function newAccount() {
  return { email: `e2e-${randomUUID()}@example.com`, password: `e2e-${randomUUID()}` };
}

export async function register(page: Page, account = newAccount()) {
  await page.goto("/register");
  await page.getByLabel("Email").fill(account.email);
  await page.getByLabel(/^Password/).fill(account.password);
  await page.getByRole("button", { name: "Sign up" }).click();
  await expect(page.getByRole("textbox", { name: /^Message Chat Bot/ })).toBeVisible();
  return account;
}

export async function logIn(page: Page, account: { email: string; password: string }) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(account.email);
  await page.getByLabel("Password").fill(account.password);
  await page.getByRole("button", { name: "Log in" }).click();
}

export async function send(page: Page, text: string) {
  await page.getByRole("textbox", { name: /^Message Chat Bot/ }).fill(text);
  await page.getByRole("button", { name: "Send message" }).click();
}

export async function mockProviders(page: Page) {
  const model = (id: string, label: string) => ({ id, label, context_window: 1000 });
  await page.route("**/api/providers", (route) =>
    route.fulfill({
      json: [
        { id: "openai", label: "OpenAI", enabled: false, models: [model("gpt-4o-mini", "GPT-4o mini")] },
        { id: "groq", label: "Groq", enabled: true, models: [model("groq/test", "Test Model")] },
      ],
    }),
  );
}

/**
 * Replaces POST /api/chat with a fake stream that emits one event at a time,
 * so streaming behaviour can be tested without calling a model provider.
 * (route.fulfill would deliver the whole body at once.)
 */
export async function mockChatStream(
  page: Page,
  { chunks, delayMs = 100, error }: { chunks: string[]; delayMs?: number; error?: string },
) {
  await page.addInitScript(
    ({ chunks, delayMs, error }) => {
      const realFetch = window.fetch.bind(window);
      window.fetch = async (input, init) => {
        if (!String(input).endsWith("/api/chat") || init?.method !== "POST") return realFetch(input, init);
        const events: [string, object][] = [
          ["start", { conversation_id: "e2e-conversation", request_id: "e2e-request", user_message_id: "e2e-message" }],
          ...chunks.map((content): [string, object] => ["token", { content }]),
          error
            ? ["error", { message: error }]
            : ["done", {}],
        ];
        const encoder = new TextEncoder();
        const body = new ReadableStream({
          async start(controller) {
            for (const [event, data] of events) {
              await new Promise((resolve) => setTimeout(resolve, delayMs));
              if (init.signal?.aborted) return;
              controller.enqueue(encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`));
            }
            controller.close();
          },
        });
        return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
      };
    },
    { chunks, delayMs, error },
  );
  await page.route("**/api/chat/*/cancel", (route) => route.fulfill({ json: { cancelled: true } }));
}
