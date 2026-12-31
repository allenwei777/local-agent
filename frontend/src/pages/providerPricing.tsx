import type { Profile } from "../api/providers";

export const silicon = "https://api.siliconflow.cn/v1";
export const pricingDate = "2026-12-30";

// https://www.siliconflow.cn/pricing and /models/{encodeURIComponent(id)}
// Only include IDs with free inference across all applicable price tiers.
const freeModels = new Map([
  ["Qwen/Qwen3.5-4B", "对话"],
  ["Qwen/Qwen2.5-7B-Instruct", "对话"],
  ["THUDM/GLM-4-9B-0414", "对话"],
  ["THUDM/GLM-Z1-9B-0414", "对话"],
  ["tencent/Hunyuan-MT-7B", "翻译"],
  ["PaddlePaddle/PaddleOCR-VL-1.5", "文字识别"],
  ["BAAI/bge-m3", "嵌入"],
  ["BAAI/bge-large-en-v1.5", "嵌入"],
  ["BAAI/bge-large-zh-v1.5", "嵌入"],
  ["BAAI/bge-reranker-v2-m3", "重排"],
  ["Kwai-Kolors/Kolors", "生图"],
  ["FunAudioLLM/SenseVoiceSmall", "语音识别"],
]);

export function modelPricing(profile: Pick<Profile, "preset" | "base_url">, ids: string[]) {
  const official = profile.preset === "siliconflow" && profile.base_url === silicon;
  const free = ids.filter(id => official && freeModels.has(id));
  const ordered = free.length ? [...free, ...ids.filter(id => !freeModels.has(id))] : ids;
  function render({ value }: { value?: string | number | null }) {
    const kind = official && typeof value === "string" && freeModels.get(value);
    return kind ? <><span className="provider-free">免费{kind === "对话" ? "" : " · " + kind}</span>{value}</> : value;
  }
  return { official, count: free.length, options: ordered.map(value => ({ value })), render };
}
