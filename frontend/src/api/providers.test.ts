import { afterEach, describe, expect, it, vi } from "vitest";
import { checkProvider, providers, type Provider, type Profile } from "./providers";

const profile: Profile = {
  preset: "custom", enabled: true, display_name: "test", base_url: "https://example.com/v1", models: [],
};
const row: Provider = {
  provider_id: "demo", revision: 2, status: "configured", has_api_key: true, profile,
};
afterEach(() => vi.unstubAllGlobals());

describe("provider settings client", () => {
  it("only sends secrets on explicit writes, and distinguishes preserve from clear", async () => {
    const send = vi.fn().mockImplementation(() => Response.json(row));
    vi.stubGlobal("fetch", send);
    await providers.save(undefined, profile, "synthetic");
    await providers.save(row, profile);
    await providers.save(row, profile, null);
    expect(send.mock.calls.map(([path, init]) => [path, init.method, JSON.parse(init.body)])).toEqual([
      ["/api/chat/providers", "POST", { profile, api_key: "synthetic" }],
      ["/api/chat/providers/demo?expected_revision=2", "PUT", { profile }],
      ["/api/chat/providers/demo?expected_revision=2", "PUT", { profile, api_key: null }],
    ]);
  });

  it("uses the local backend and sends only saved identity, revision and optional model", async () => {
    const send = vi.fn().mockImplementation(() => Response.json({models: []}));
    vi.stubGlobal("fetch", send);
    await providers.list();
    const {signal} = new AbortController();
    await checkProvider(row, undefined, signal, vi.fn());
    await checkProvider(row, "org/chat", signal, vi.fn());
    expect(send.mock.calls.map(([path, init]) => [path, init.method, init.body])).toEqual([
      ["/api/chat/providers", "GET", undefined],
      ["/api/chat/providers/demo/check", "POST", JSON.stringify({ expected_revision: 2 })],
      ["/api/chat/providers/demo/check", "POST", JSON.stringify({ expected_revision: 2, model: "org/chat" })],
    ]);
  });

  it("surfaces stale edits without automatic retries", async () => {
    const send = vi.fn().mockResolvedValue(Response.json({detail:"请刷新"}, {status:409}));
    vi.stubGlobal("fetch", send);
    await expect(providers.remove(row)).rejects.toThrow("请刷新");
    expect(send).toHaveBeenCalledTimes(1);
  });
});

it("handles split progress lines and passes cancellation to fetch", async () => {
  const bytes = new TextEncoder().encode('{"stage":"headers","ms":5}\n{"stage":"done","ms":50,"models":["示例"]}\n');
  const stream = new ReadableStream({start(c) {
    for (const b of bytes) c.enqueue(Uint8Array.of(b));
    c.close();
  }});
  const send = vi.fn().mockResolvedValue(new Response(stream, {headers: {"Content-Type":"application/x-ndjson"}}));
  vi.stubGlobal("fetch", send);
  const {signal} = new AbortController();
  const update = vi.fn();
  const result = await checkProvider(row, undefined, signal, update);
  expect(result.models).toEqual(["示例"]);
  expect(update.mock.calls.map(([e]) => e.stage)).toEqual(["headers", "done"]);
  expect(send.mock.calls[0][1].signal).toBe(signal);
});

it.each([
  ['{"stage":"error","ms":15000,"detail":"流式输出超时"}\n', "流式输出超时"],
  ['{"stage":"headers","ms":1}\n', "中断"],
])("rejects failed or partial checks without retrying", async (body, message) => {
  const send = vi.fn().mockResolvedValue(new Response(body, {headers: {"Content-Type":"application/x-ndjson"}}));
  vi.stubGlobal("fetch", send);
  await expect(checkProvider(row, "test", new AbortController().signal, vi.fn())).rejects.toThrow(message);
  expect(send).toHaveBeenCalledTimes(1);
});

it("updates or clears a credential without submitting profile changes", async () => {
  const send = vi.fn().mockImplementation(() => Response.json(row));
  vi.stubGlobal("fetch", send);
  await providers.setCredential(row, "new-synthetic-key");
  await providers.setCredential(row, null);
  expect(send.mock.calls.map(([path, request]) => [path, request.method, JSON.parse(request.body)])).toEqual([
    ["/api/chat/providers/demo/credential?expected_revision=2", "PUT", { api_key: "new-synthetic-key" }],
    ["/api/chat/providers/demo/credential?expected_revision=2", "PUT", { api_key: null }],
  ]);
});

it("opts an existing key into local persistence without sending it back from the browser", async () => {
  const send = vi.fn().mockImplementation(() => Response.json(row));
  vi.stubGlobal("fetch", send);
  await providers.setCredential(row, undefined, true);
  expect(JSON.parse(send.mock.calls[0][1].body)).toEqual({ remember_key: true });
});
