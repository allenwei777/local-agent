import { expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { modelPricing, silicon } from "./providerPricing";

const model = "Qwen/Qwen3.5-4B";
const profile = { preset: "siliconflow", base_url: silicon } as const;

it("pins verified IDs without changing the submitted values or source order", () => {
  const other = ["Qwen/Qwen3.5-9B", "Pro/" + model, "deepseek-ai/DeepSeek-V4.1-Flash", "unknown"];
  const ids = [...other, model];
  const pricing = modelPricing(profile, ids);
  expect(pricing.count).toBe(1);
  expect(pricing.options.map(o => o.value)).toEqual([model, ...other]);
  expect(ids).toEqual([...other, model]);
  for (const value of other) expect(pricing.render({ value })).toBe(value);
});

it("marks saved and typed IDs without fetching a catalog and distinguishes embeddings", () => {
  const { render } = modelPricing(profile, []);
  expect(renderToStaticMarkup(render({ value: model }))).toContain("免费");
  expect(renderToStaticMarkup(render({ value: "BAAI/bge-m3" }))).toContain("免费 · 嵌入");
});

it("does not transfer pricing to a custom preset or another endpoint", () => {
  for (const config of [{ ...profile, preset: "custom" as const }, { ...profile, base_url: silicon + "/other" }]) {
    const pricing = modelPricing(config, [model]);
    expect(pricing.count).toBe(0);
    expect(pricing.render({ value: model })).toBe(model);
  }
});
