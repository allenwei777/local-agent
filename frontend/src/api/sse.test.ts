import { afterEach, describe, expect, it, vi } from "vitest";
import { consumeSSE, streamChat, streamOnlineChat } from "./sse";
import type { StreamEvent } from "./types";

function stream(text: string, stride = 1) {
  const bytes = new TextEncoder().encode(text);
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (let i = 0; i < bytes.length; i += stride) controller.enqueue(bytes.slice(i, i + stride));
      controller.close();
    },
  });
}
afterEach(()=>vi.unstubAllGlobals());
describe('chat transport failures',()=>{
  it('HTTP rejection never emits a saved-turn meta event',async()=>{
    vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({detail:'No indexed evidence available'}),{status:409,headers:{'Content-Type':'application/json'}})));
    const seen:StreamEvent[]=[];
    await expect(streamChat({message:'q',model:'local'},e=>seen.push(e),new AbortController().signal)).rejects.toThrow('No indexed evidence');
    expect(seen).toEqual([]);
  });
  it('preserves accepted meta and partial content before a broken stream',async()=>{
    vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(stream('data: {"type":"meta","conversation_id":"test"}\n\ndata: {"type":"token","content":"partial"}\n\n'))));
    const seen:StreamEvent[]=[];
    await expect(streamChat({message:'q',model:'local'},e=>seen.push(e),new AbortController().signal)).rejects.toThrow('before generation completed');
    expect(seen.map(e=>e.type)).toEqual(['meta','token']);
  });
});

it("sends only the current online turn to the local backend without fallback", async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(stream(
    'data: {"type":"meta","conversation_id":"online-chat"}\n\n' +
    'data: {"type":"error","error":"服务限流"}\n\n',
  )));
  vi.stubGlobal("fetch", fetchMock);
  const seen: StreamEvent[] = [];
  const { signal } = new AbortController();
  await streamOnlineChat(
    { provider_id: "online-provider", revision: 2, model: "sample/text" },
    "本轮合成文字",
    "online-chat",
    event => seen.push(event),
    signal,
  );
  expect(fetchMock).toHaveBeenCalledTimes(1);
  const [path, init] = fetchMock.mock.calls[0];
  expect(path).toBe("/api/chat/providers/online-provider/stream");
  expect(init.signal).toBe(signal);
  expect(JSON.parse(init.body)).toEqual({
    expected_revision: 2,
    model: "sample/text",
    message: "本轮合成文字",
    conversation_id: "online-chat",
    confirmed: true,
  });
  expect(seen.map(event => event.type)).toEqual(["meta", "error"]);
});

it("keeps the conversation ID when switching online models with authorized history", async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(stream('data: {"type":"done"}\n\n')));
  vi.stubGlobal("fetch", fetchMock);
  await streamOnlineChat(
    { provider_id: "online-provider", revision: 2, model: "sample/second-model" },
    "接着回答",
    "existing-online-chat",
    () => undefined,
    new AbortController().signal,
    true,
  );
  expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
    expected_revision: 2, model: "sample/second-model", message: "接着回答",
    conversation_id: "existing-online-chat", confirmed: true, include_history: true,
  });
});

describe("SSE reader", () => {
  it("handles arbitrary UTF-8 byte boundaries and CRLF", async () => {
    const seen: StreamEvent[] = [];
    await consumeSSE(stream('data: {"type":"token","content":"你好"}\r\n\r\ndata: {"type":"done"}\r\n\r\n'), event => seen.push(event));
    expect(seen.map(e => e.type)).toEqual(["token", "done"]);
    expect(seen[0].content).toBe("你好");
  });
  it("rejects a premature end", async () => {
    await expect(consumeSSE(stream('data: {"type":"token","content":"x"}\n\n'), () => undefined)).rejects.toThrow("before generation completed");
  });
  it("recognizes terminal error", async () => {
    const seen: StreamEvent[] = [];
    await consumeSSE(stream('data: {"type":"error","error":"offline"}\n\n'), e => seen.push(e));
    expect(seen[0].error).toBe("offline");
  });
  it("rejects malformed JSON", async () => {
    await expect(consumeSSE(stream("data: not-json\n\n"), () => undefined)).rejects.toThrow();
  });
  it("handles terminal frame without trailing newline", async () => {
    await consumeSSE(stream('data: {"type":"done"}'), () => undefined);
  });
  it("accepts thinking events before tokens", async () => {
    const seen: StreamEvent[] = [];
    await consumeSSE(stream('data: {"type":"thinking","content":"想"}\n\ndata: {"type":"token","content":"答"}\n\ndata: {"type":"done"}\n\n'), e => seen.push(e));
    expect(seen.map(e => e.type)).toEqual(["thinking", "token", "done"]);
    expect(seen[0].content).toBe("想");
  });
});
