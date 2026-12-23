import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import RuleAuthoringWorkspace, { defaultConstraint, draftIsStale, publishGate } from "./RuleAuthoringWorkspace";

type SessionLike = NonNullable<Parameters<typeof publishGate>[0]["session"]>;
type DraftLike = NonNullable<Parameters<typeof publishGate>[0]["draft"]>;

function session(overrides: Partial<SessionLike> = {}): SessionLike {
  return {
    id: "s1", rule_set_id: "RS-AUTH-12345678",
    domain: "activity_registration",
    domain_config: {
      key: "activity_registration", label: "活动报名材料",
      fields: ["申请人姓名"], field_labels: { "申请人姓名": "申请人姓名" },
      events: { all: "全部活动" }, material_events: ["campus"],
      scopes: { all: "所有人" }, material_scopes: ["student"],
      kinds: ["required"], kind_labels: { required: "必填" },
      formats_by_field: {}, format_labels: {}, numeric_fields: ["年龄"],
    },
    source: "申请人姓名必填。", title: "测试",
    status: "draft", model: "test", error: null, messages: [], revisions: [], publications: [],
    latest_revision: 1, latest_draft_sha: "a".repeat(64), latest_ok: true,
    needs_publish: true, latest_published: false, next_version: "1.0.0", latest_publication: null,
    ...overrides,
  };
}

function draft(overrides: Partial<DraftLike> = {}): DraftLike {
  return {
    id: "RS-AUTH-12345678", version: "1.0.0", title: "测试", source: "申请人姓名必填。",
    rules: [], issues: [], coverage: [],
    ...overrides,
  };
}

describe("rule authoring draft helpers", () => {
  it("uses contract-compatible constraint defaults for each rule kind", () => {
    expect(defaultConstraint("required", "申请人姓名")).toBeNull();
    expect(defaultConstraint("format", "联系人邮箱")).toEqual({ format: "email" });
    expect(defaultConstraint("format", "手机号")).toEqual({ format: "phone_cn" });
    expect(defaultConstraint("length", "申请人姓名")).toEqual({ min: 1, max: 100 });
    expect(defaultConstraint("range", "年龄")).toEqual({ min: 16, max: 120 });
    expect(defaultConstraint("format", "开票日期", { "开票日期": ["date_iso"] })).toEqual({ format: "date_iso" });
    expect(defaultConstraint("formula", "价税合计")).toMatchObject({ left: "价税合计", operator: "sum", tolerance: 0.01 });
  });

  it("marks a draft stale when requirements changed after generation", () => {
    expect(draftIsStale(session(), draft())).toBe(false);
    expect(draftIsStale(session({ source: "新的需求原文" }), draft())).toBe(true);
    expect(draftIsStale(null, draft())).toBe(false);
  });

  it("allows publishing only after validation, save and explicit human check", () => {
    expect(publishGate({ session: session(), draft: draft(), checked: false, dirty: false })).toMatchObject({
      allowed: false, message: "请先勾选“我已核对规则、问题与原文依据”",
    });
    expect(publishGate({ session: session(), draft: draft(), checked: true, dirty: true })).toMatchObject({
      allowed: false, message: "有未保存修改，请先保存为新修订",
    });
    expect(publishGate({ session: session({ source: "新原文" }), draft: draft(), checked: true, dirty: false })).toMatchObject({
      allowed: false, message: "需求原文已更新，请重新生成草稿",
    });
    expect(publishGate({ session: session({ latest_ok: false }), draft: draft(), checked: true, dirty: false }).allowed).toBe(false);
    expect(publishGate({ session: session({ needs_publish: false }), draft: draft(), checked: true, dirty: false }).allowed).toBe(false);
    expect(publishGate({ session: session(), draft: draft(), checked: true, dirty: false })).toEqual({
      allowed: true, message: "将冻结为 RS-AUTH-12345678@1.0.0，发布后可在材料预审中选择",
    });
  });
});

describe("rule authoring onboarding", () => {
  it("explains conversation-first authoring and human publication boundary", () => {
    const html = renderToStaticMarkup(<RuleAuthoringWorkspace />);
    expect(html).toContain("用自然语言生成材料预审规则集");
    expect(html).toContain("开始对话");
    expect(html).toContain("材料预审只使用已发布的冻结版本");
  });
});
