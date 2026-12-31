import { responseError } from "./client";

export interface Profile {
  preset: "custom" | "siliconflow";
  display_name: string;
  base_url: string;
  models: string[];
  enabled: boolean;
}
export interface Provider {
  provider_id: string;
  revision: number;
  profile?: Profile;
  status: "disabled" | "configured" | "missing_key" | "invalid";
  has_api_key: boolean;
  credential_storage?: "memory" | "launch" | "device";
  remember_key?: boolean;
}

async function request<T>(path = "", method = "GET", body?: unknown): Promise<T> {
  const res = await fetch("/api/chat/providers" + path, {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await responseError(res));
  return res.status === 204 ? undefined as T : res.json();
}
function resource(p: Provider) {
  return "/" + encodeURIComponent(p.provider_id) + "?expected_revision=" + p.revision;
}
export const providers = {
  list: () => request<{ external_providers: Provider[]; device_key_store?: "macos" | "windows" | null }>(),
  save: (p: Provider | undefined, profile: Profile, api_key?: string | null, remember_key?: boolean) =>
    request<Provider>(p ? resource(p) : "", p ? "PUT" : "POST", { profile, api_key, remember_key }),
  setCredential: (p: Provider, api_key?: string | null, remember_key?: boolean) =>
    request<Provider>("/" + encodeURIComponent(p.provider_id) + "/credential?expected_revision=" + p.revision,
      "PUT", { api_key, remember_key }),
  remove: (p: Provider) => request<void>(resource(p), "DELETE"),
};

export type ProbeEvent = {
  stage: "headers" | "content" | "ok_reply" | "done" | "error";
  ms: number;
  detail?: string;
  models?: string[];
  ok?: boolean;
};

export async function checkProvider(
  row: Provider, model: string | undefined, signal: AbortSignal, update: (event: ProbeEvent) => void,
) {
  const res = await fetch("/api/chat/providers/" + encodeURIComponent(row.provider_id) + "/check", {
    method: "POST", signal,
    headers: { "Content-Type": "application/json", Accept: "application/x-ndjson" },
    body: JSON.stringify({ expected_revision: row.revision, model }),
  });
  if (!res.ok) throw new Error(await responseError(res));
  // Older local servers return a single JSON result and have no timing data.
  if (!res.headers.get("content-type")?.includes("application/x-ndjson")) return await res.json() as ProbeEvent;
  if (!res.body) throw new Error("本机服务未返回验证结果");
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) throw new Error("与本机服务的连接中断，未收到完整验证结果。");
      const lines = (pending + value).split("\n");
      pending = lines.pop()!;
      for (const line of lines) {
        if (!line.trim()) continue;
        const event: ProbeEvent = JSON.parse(line);
        update(event);
        if (event.stage === "error") throw new Error(event.detail);
        if (event.stage === "done") return event;
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}
