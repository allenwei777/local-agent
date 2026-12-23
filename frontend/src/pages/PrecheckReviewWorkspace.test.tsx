import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import {
  DraftReviewPanel, MaterialLimitBanner, confirmGate, describeLimit, taskActionFlags, taskStatusLabel,
} from "./PrecheckReviewWorkspace";
import type { Review } from "./PrecheckReviewWorkspace";

function draftReview(overrides: Partial<Review> = {}): Review {
  return {
    review_id: "r1", status: "draft_ready", created_at: "2026-12-23T00:00:00Z",
    material_id: "m1", rule_set_id: "RS-ACTIVITY-V2", rule_set_version: "2.0.0",
    event: "campus", applicant: "student", model: "qwen4-test",
    steps: { lookup: { status: "succeeded", attempts: 1 }, extract: { status: "succeeded", attempts: 1 },
      validate: { status: "succeeded", attempts: 1 }, draft: { status: "succeeded", attempts: 1 } },
    draft: {
      draft_id: "a".repeat(64), items: [], rule_citations: [], missing_evidence: [], blocking: [], reviewable: true,
    },
    ...overrides,
  };
}

describe("precheck material limit and confirmation gates", () => {
  it("shows current, max, exceeded and delete counts when over limit", () => {
    expect(describeLimit(48000, 48000)).toEqual({ overLimit: false, overBy: 0, message: "材料合计 48000 / 48000 字" });
    const html = renderToStaticMarkup(<MaterialLimitBanner totalChars={50020} maxChars={48000} />);
    expect(html).toContain("当前 50020 字");
    expect(html).toContain("最多 48000 字");
    expect(html).toContain("超出 2020 字");
    expect(html).toContain("请删减 2020 字");
    expect(html).toContain('role="alert"');
  });

  it("hides the banner when material fits", () => {
    expect(renderToStaticMarkup(<MaterialLimitBanner totalChars={48000} maxChars={48000} />)).toBe("");
  });

  it("blocks confirmation when evidence is incomplete or rules conflict", () => {
    const blocking = draftReview();
    blocking.draft!.blocking = ["手机号", "联系人邮箱"];
    expect(confirmGate(blocking, "a".repeat(64))).toEqual({
      allowed: false, message: "存在不能确认的字段：手机号、联系人邮箱。请先核对依据。",
    });
    expect(confirmGate(draftReview({ status: "failed", draft: null }), "").allowed).toBe(false);
  });

  it("requires checking the current draft id before confirmation", () => {
    expect(confirmGate(draftReview(), "").allowed).toBe(false);
    expect(confirmGate(draftReview(), "b".repeat(64)).allowed).toBe(false);
    expect(confirmGate(draftReview(), "a".repeat(64))).toEqual({
      allowed: true, message: "可以确认完成（仅记录本地人工核对）",
    });
    expect(confirmGate(draftReview({ status: "completed" }), "a".repeat(64)).allowed).toBe(false);
  });
});


describe("draft review panel rendering", () => {
  it("shows dual evidence, highlighted source, blocking warning and no confirm action when blocked", () => {
    const review = draftReview();
    review.draft!.items = [{
      field: "手机号", status: "依据不全", rule_ids: [], value: null,
      citations: [],
    }];
    review.draft!.blocking = ["手机号"];
    review.draft!.missing_evidence = ["手机号"];
    review.draft!.rule_citations = [{ rule_id: "R8", paragraph_id: "P8", line: 8, text: "所有报名人须填写手机号。" }];
    const material = {
      material_id: "m1", total_chars: 60, blocks: [], files: [{
        file_id: "F1", name: "application.md", char_count: 60,
        text: "申请人：小林\n手机号：未知",
        blocks: [{ block_id: "F1:B1", file_id: "F1", start_line: 1, end_line: 2, text: "申请人：小林\n手机号：未知" }],
      }],
    };
    const html = renderToStaticMarkup(<DraftReviewPanel review={review} material={material}
      reviewedDraft="" confirmBusy={false} selectedRule={null} selectedCitation={null}
      onReviewedChange={() => {}} onConfirm={() => {}} onSelectRule={() => {}} onSelectCitation={() => {}} />);
    expect(html).toContain("双证据草稿核对");
    expect(html).toContain("不能确认的字段：手机号");
    expect(html).toContain("所有报名人须填写手机号。");
    expect(html).toContain("材料原文与文本块");
    expect(html).not.toContain(">确认完成<");
  });

  it("shows the confirm action but keeps it disabled until the draft is checked", () => {
    const review = draftReview();
    review.draft!.items = [{ field: "申请人姓名", status: "齐全", rule_ids: ["R1"], value: "小林",
      citations: [{ file_id: "F1", block_id: "F1:B1", start_line: 1, end_line: 1, quote: "申请人：小林" }] }];
    review.draft!.rule_citations = [{ rule_id: "R1", paragraph_id: "P2", line: 2, text: "所有报名人必须填写申请人姓名。" }];
    const html = renderToStaticMarkup(<DraftReviewPanel review={review} material={null}
      reviewedDraft="" confirmBusy={false} selectedRule={null} selectedCitation={null}
      onReviewedChange={() => {}} onConfirm={() => {}} onSelectRule={() => {}} onSelectCitation={() => {}} />);
    expect(html).toContain("确认完成");
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>.*确认完成/s);
    expect(html).toContain("不代表报名通过或业务审批通过");
  });
});


describe("precheck task action gates", () => {
  it("offers cancel only while running and retry only after failure or cancel", () => {
    expect(taskActionFlags({ status: "running", archived: false })).toEqual({
      canCancel: true, canRetry: false, canArchive: false, canUnarchive: false, canDelete: false,
    });
    expect(taskActionFlags({ status: "failed", archived: false })).toEqual({
      canCancel: false, canRetry: true, canArchive: true, canUnarchive: false, canDelete: true,
    });
    expect(taskActionFlags({ status: "cancelled", archived: true })).toEqual({
      canCancel: false, canRetry: true, canArchive: false, canUnarchive: true, canDelete: true,
    });
    expect(taskActionFlags({ status: "completed", archived: false }).canRetry).toBe(false);
    expect(taskStatusLabel("cancelled")).toBe("已取消");
    expect(taskStatusLabel("unknown")).toBe("unknown");
  });
});
