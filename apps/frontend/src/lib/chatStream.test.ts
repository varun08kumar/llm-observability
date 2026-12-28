// @vitest-environment node
import { afterEach, expect, it, vi } from "vitest";
import { streamChat } from "./chatStream";

vi.mock("./api", () => ({ API_BASE: "/api", readCookie: () => "", sessionId: () => "session" }));

afterEach(() => vi.unstubAllGlobals());

it("reads events that are split across network chunks", async () => {
  const wire = 'event: token\r\ndata: {"content":"Hel"}\r\n\r\nevent: token\r\ndata: {"content":"lo"}\r\n\r\nevent: done\r\ndata: {}\r\n\r\n';
  const bytes = new TextEncoder().encode(wire);
  const body = new ReadableStream({
    start(controller) {
      for (let i = 0; i < bytes.length; i += 7) controller.enqueue(bytes.slice(i, i + 7));
      controller.close();
    },
  });
  vi.stubGlobal("fetch", async () => new Response(body));

  const tokens: string[] = [];
  await new Promise<void>((resolve, reject) => {
    streamChat(
      { message: "hi", conversation_id: null, model: "m" },
      { onToken: (t) => tokens.push(t), onDone: () => resolve(), onError: reject },
    );
  });

  expect(tokens).toEqual(["Hel", "lo"]);
});
