import { useEffect, useRef, useState } from "react";
import type { ChangeEvent, MouseEvent } from "react";
import { Alert, Button, Checkbox, Input, Progress, Select, Steps, Table, Tag, Typography } from "antd";

export type DomainConfig = {
  key: string;
  label: string;
  fields: string[];
  field_labels: Record<string, string>;
  events: Record<string, string>;
  material_events: string[];
  scopes: Record<string, string>;
  material_scopes: string[];
  kinds: string[];
  kind_labels: Record<string, string>;
  formats_by_field: Record<string, string[]>;
  format_labels: Record<string, string>;
  numeric_fields: string[];
};
export type RuleSetVersion = {
  rule_set_id: string; version: string; domain?: string; title: string; snapshot_sha256: string; created_at: string; active: boolean;
};
export type MaterialBlock = {
  block_id: string; file_id: string; start_line: number; end_line: number; text: string; page?: number;
};
export type MaterialFile = {
  file_id: string; name: string; suffix?: string; size_bytes?: number; char_count: number; text: string; blocks: MaterialBlock[];
};
export type Material = {
  material_id: string; fingerprint_sha256?: string; files: MaterialFile[]; blocks: MaterialBlock[]; total_chars: number; created_at?: string;
};
export type Citation = {
  file_id: string; block_id: string; start_line: number; end_line: number; quote: string;
};
export type ReviewItem = {
  field: string; status: string; statuses?: string[]; reason?: string; rule_ids: string[]; citations: Citation[];
  value?: string | null; present?: boolean | null;
};
export type RuleCitation = { rule_id: string; paragraph_id?: string; line: number; text: string };
export type Draft = {
  draft_id: string; facts?: unknown[]; items: ReviewItem[]; rule_citations: RuleCitation[];
  rule_set_issues?: unknown[]; missing_evidence: string[]; blocking: string[]; reviewable: boolean;
};
export type Review = {
  review_id: string; status: string; created_at: string; material_id: string;
  rule_set_id: string; rule_set_version: string; event: string; applicant: string; model?: string;
  steps: Record<string, { status: string; attempts?: number; error?: string }>;
  draft: Draft | null; confirmation?: { draft_id: string; confirmed_at: string };
  error?: { code: string; message: string }; raw_model_output?: string;
};
type Config = { max_material_chars: number; model: string; num_ctx?: number; extract_timeout_seconds?: number; retention_days?: number };
type TaskSummary = {
  review_id: string; status: string; created_at?: string; updated_at?: string; archived?: boolean;
  material_id?: string; rule_set_id?: string; rule_set_version?: string; event?: string; applicant?: string;
  draft_id?: string | null; blocking?: string[]; confirmed_at?: string | null;
  error_code?: string | null; error_message?: string | null; retry_count?: number;
};
type TaskScope = "active" | "archived" | "all";

const REVIEW_KEY = "local-agent.precheck-review.v1";
const MATERIAL_KEY = "local-agent.precheck-material.v1";
const RULE_KEY = "local-agent.precheck-ruleset.v1";
const DEFAULT_MAX_MATERIAL_CHARS = 48000;
const EVENTS: Record<string, string> = { campus: "校园交流会", community: "社区志愿活动", lecture: "公开讲座" };
const APPLICANTS: Record<string, string> = { student: "学生", staff: "工作人员" };
const STATUS_LABELS: Record<string, string> = {
  pending: "尚未运行", running: "执行中", draft_ready: "草稿已生成，待人工核对", completed: "已确认 · 完成", failed: "失败", cancelled: "已取消",
};
const TASK_STATUS_LABELS: Record<string, string> = {
  pending: "排队中", running: "执行中", draft_ready: "草稿待核对", completed: "已确认", failed: "失败", cancelled: "已取消",
};
const STEP_LABELS: [string, string][] = [
  ["lookup", "查询规则与材料"], ["extract", "抽取事实"], ["validate", "校验引用"], ["draft", "生成草稿"],
];
const STEP_ERRORS: Record<string, string> = {
  timeout: "超时", interrupted: "执行中断", model_error: "模型异常", extraction_failed: "引用或结构校验失败",
};
const ACCEPT = ".md,.markdown,.txt,.json,.csv,.yaml,.yml,.html,.py,.js,.ts,.docx,.xlsx,.pptx,.pdf";

type ApiError = Error & { body?: Record<string, unknown>; status?: number };

function keyOf(rule: Pick<RuleSetVersion, "rule_set_id" | "version">) {
  return `${rule.rule_set_id}@@${rule.version}`;
}

function errorText(body: unknown, fallback: string) {
  if (body && typeof body === "object") {
    const row = body as Record<string, unknown>;
    if (typeof row.message === "string" && row.message) return row.message;
    if (typeof row.detail === "string" && row.detail) return row.detail;
    if (row.detail && typeof row.detail === "object" && typeof (row.detail as Record<string, unknown>).message === "string") {
      return (row.detail as Record<string, unknown>).message as string;
    }
  }
  return fallback;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  const body = await response.json().catch(() => null) as Record<string, unknown> | null;
  if (!response.ok) {
    const error = new Error(errorText(body, `请求失败（${response.status}）`)) as ApiError;
    error.body = body ?? undefined;
    error.status = response.status;
    throw error;
  }
  return body as T;
}

export function describeLimit(totalChars: number, maxChars: number) {
  const overLimit = totalChars > maxChars;
  return {
    overLimit,
    overBy: Math.max(0, totalChars - maxChars),
    message: overLimit
      ? `材料合计超过上限：当前 ${totalChars} 字，最多 ${maxChars} 字，超出 ${totalChars - maxChars} 字，请删减 ${totalChars - maxChars} 字后再预审。`
      : `材料合计 ${totalChars} / ${maxChars} 字`,
  };
}

export function taskActionFlags(task: Pick<TaskSummary, "status" | "archived">) {
  return {
    canCancel: task.status === "running" || task.status === "pending",
    canRetry: task.status === "failed" || task.status === "cancelled",
    canArchive: !task.archived && task.status !== "running",
    canUnarchive: Boolean(task.archived),
    canDelete: task.status !== "running",
  };
}

export function taskStatusLabel(status: string) {
  return TASK_STATUS_LABELS[status] || status;
}

export function confirmGate(review: Review | null, reviewedDraft: string) {
  if (!review) return { allowed: false, message: "尚未生成草稿" };
  if (review.status === "completed") return { allowed: false, message: "已确认 · 完成" };
  if (review.status !== "draft_ready" || !review.draft) return { allowed: false, message: "草稿尚未生成，不能确认" };
  if (review.draft.blocking.length > 0) {
    return { allowed: false, message: `存在不能确认的字段：${review.draft.blocking.join("、")}。请先核对依据。` };
  }
  if (reviewedDraft !== review.draft.draft_id) return { allowed: false, message: "请先勾选“我已核对材料和规则原文”" };
  return { allowed: true, message: "可以确认完成（仅记录本地人工核对）" };
}

export function MaterialLimitBanner({ totalChars, maxChars }: { totalChars: number; maxChars: number }) {
  const limit = describeLimit(totalChars, maxChars);
  if (!limit.overLimit) return null;
  return <Alert className="precheck-limit-banner" type="error" showIcon role="alert" message={limit.message} />;
}

function StatusTag({ status }: { status: string }) {
  const color = status === "齐全" ? "green" : status === "选填" ? "blue"
    : status === "缺项" || status === "格式错误" || status === "长度超限" || status === "超出范围" || status === "计算错误" ? "orange"
      : status === "依据不全" || status === "无依据" || status === "规则冲突" || status === "待确认" ? "red" : "default";
  return <Tag color={color}>{status}</Tag>;
}

function StepStatusTag({ status }: { status: string }) {
  const color = status === "completed" ? "green" : status === "failed" ? "red" : status === "draft_ready" ? "blue"
    : status === "running" ? "processing" : status === "cancelled" ? "orange" : "default";
  return <Tag color={color} className="precheck-status">{STATUS_LABELS[status] || status}</Tag>;
}

function stepStatus(status?: string): "wait" | "process" | "finish" | "error" {
  if (status === "succeeded") return "finish";
  if (status === "failed") return "error";
  if (status === "running") return "process";
  return "wait";
}

function scrollToId(target: string) {
  const node = document.getElementById(target);
  if (!node) return;
  node.focus({ preventScroll: true });
  node.scrollIntoView({ block: "center", inline: "nearest" });
}

function jumpTo(event: MouseEvent<HTMLAnchorElement>, target: string, onSelect: () => void) {
  event.preventDefault();
  onSelect();
  window.requestAnimationFrame(() => scrollToId(target));
}

function LineRange({ block }: { block: Pick<MaterialBlock, "start_line" | "end_line"> }) {
  return <>{block.start_line === block.end_line ? `第 ${block.start_line} 行` : `第 ${block.start_line}–${block.end_line} 行`}</>;
}

function BlockText({ block, quote }: { block: MaterialBlock; quote?: string }) {
  if (!quote || !block.text.includes(quote)) return <>{block.text}</>;
  const index = block.text.indexOf(quote);
  return <>{block.text.slice(0, index)}<mark>{block.text.slice(index, index + quote.length)}</mark>{block.text.slice(index + quote.length)}</>;
}

export function MaterialPreview({
  material, selectedCitation, onSelectCitation,
}: {
  material: Material;
  selectedCitation: Citation | null;
  onSelectCitation: (citation: Citation) => void;
}) {
  return <section className="precheck-material-preview" aria-label="材料文本块预览">
    <h3>材料原文与文本块</h3>
    {material.files.map(file => (
      <article className="precheck-material-file" key={file.file_id}>
        <p className="precheck-file-heading"><strong>{file.name}</strong><span>{file.file_id} · {file.char_count} 字 · {file.blocks.length} 块</span></p>
        {file.blocks.map(block => {
          const selected = selectedCitation?.block_id === block.block_id;
          return <div key={block.block_id} id={`precheck-material-${block.block_id}`} tabIndex={-1}
            className="precheck-source precheck-material-block" data-selected={selected}
            onClick={() => {
              const citation = selectedCitation?.block_id === block.block_id ? selectedCitation : null;
              if (citation) onSelectCitation(citation);
            }}>
            <p><strong>{block.block_id}</strong><span><LineRange block={block} />{block.page ? ` · 第 ${block.page} 页` : ""}</span></p>
            <pre className="precheck-block-text"><BlockText block={block} quote={selectedCitation?.block_id === block.block_id ? selectedCitation.quote : undefined} /></pre>
          </div>;
        })}
      </article>
    ))}
  </section>;
}

export function DraftReviewPanel({
  review, material, reviewedDraft, confirmBusy, selectedRule, selectedCitation,
  eventLabel, applicantLabel,
  onReviewedChange, onConfirm, onSelectRule, onSelectCitation,
}: {
  review: Review;
  material: Material | null;
  reviewedDraft: string;
  confirmBusy: boolean;
  selectedRule: string | null;
  selectedCitation: Citation | null;
  eventLabel?: string;
  applicantLabel?: string;
  onReviewedChange: (checked: boolean) => void;
  onConfirm: () => void;
  onSelectRule: (ruleId: string) => void;
  onSelectCitation: (citation: Citation) => void;
}) {
  const draft = review.draft;
  if (!draft) return null;
  const gate = confirmGate(review, reviewedDraft);
  const blocking = draft.blocking.length > 0;
  return <section className="precheck-result precheck-review" aria-label="双证据草稿">
    <header className="precheck-review-title">
      <div>
        <h2>{review.status === "completed" ? "已确认的草稿" : "双证据草稿核对"}</h2>
        <p>{eventLabel || EVENTS[review.event] || review.event} · {applicantLabel || APPLICANTS[review.applicant] || review.applicant} · 规则集 {review.rule_set_id}@{review.rule_set_version}</p>
      </div>
      <StepStatusTag status={review.status} />
    </header>
    <div className="precheck-review-grid">
      <div>
        <h3>检查结果</h3>
        <Table<ReviewItem>
          className="precheck-result-table"
          size="small"
          pagination={false}
          rowKey="field"
          scroll={{ x: 620 }}
          dataSource={draft.items}
          columns={[
            { title: "检查项", dataIndex: "field", width: 104 },
            { title: "填写值", width: 130, render: (_, row) => row.value ?? "—" },
            {
              title: "状态", width: 104,
              render: (_, row) => <StatusTag status={row.status} />,
            },
            {
              title: "规则依据", width: 120,
              render: (_, row) => row.rule_ids.length === 0 ? <span className="precheck-muted">无适用规则</span>
                : <div className="precheck-citations">{row.rule_ids.map(id => (
                  <a key={id} aria-current={selectedRule === id ? "location" : undefined} href={`#precheck-rule-${id}`}
                    onClick={event => jumpTo(event, `precheck-rule-${id}`, () => onSelectRule(id))}>{id}</a>
                ))}</div>,
            },
            {
              title: "材料依据", width: 170,
              render: (_, row) => row.citations.length === 0 ? <span className="precheck-muted">—</span>
                : <div className="precheck-citations">{row.citations.map((citation, index) => (
                  <a key={`${citation.block_id}-${index}`} aria-current={selectedCitation?.block_id === citation.block_id && selectedCitation.quote === citation.quote ? "location" : undefined}
                    href={`#precheck-material-${citation.block_id}`}
                    onClick={event => jumpTo(event, `precheck-material-${citation.block_id}`, () => onSelectCitation(citation))}>
                    {citation.file_id} · <LineRange block={citation} />
                  </a>
                ))}</div>,
            },
          ]}
        />
        {draft.rule_set_issues && draft.rule_set_issues.length > 0 && (
          <p className="precheck-note">规则集提示：{draft.rule_set_issues.length} 条，请对照规则原文核对。</p>
        )}
        <div className="precheck-review-footer">
          {blocking && (
            <Alert type="warning" showIcon message={`不能确认的字段：${draft.blocking.join("、")}。这些字段依据不足、存在冲突或没有适用规则，请补充材料或更换规则集后重新预审。`} />
          )}
          {review.status === "draft_ready" && !blocking && (
            <div className="precheck-confirm">
              <Checkbox disabled={confirmBusy} checked={reviewedDraft === draft.draft_id}
                onChange={event => onReviewedChange(event.target.checked)}>我已核对材料和规则原文</Checkbox>
              <Button type="primary" disabled={!gate.allowed || confirmBusy} loading={confirmBusy} onClick={onConfirm}>确认完成</Button>
            </div>
          )}
          {review.status === "draft_ready" && !blocking && (
            <p className="precheck-note">确认只记录本地人工核对，不代表报名通过或业务审批通过。</p>
          )}
          {review.confirmation && (
            <p className="precheck-note">确认时间：{new Date(review.confirmation.confirmed_at).toLocaleString()}。仅记录本地核对，不代表报名通过。</p>
          )}
        </div>
      </div>
      <section className="precheck-evidence" aria-label="证据原文">
        <div className="precheck-section-heading"><h3>规则原文</h3></div>
        {draft.rule_citations.length === 0 && <Typography.Text type="secondary">本次没有可引用的规则原文。</Typography.Text>}
        {draft.rule_citations.map(row => (
          <article key={row.rule_id} id={`precheck-rule-${row.rule_id}`} tabIndex={-1}
            className="precheck-source" data-selected={selectedRule === row.rule_id}>
            <p><strong>{row.rule_id}</strong><span>{row.paragraph_id ? `${row.paragraph_id} · ` : ""}第 {row.line} 行</span></p>
            <blockquote>{row.text}</blockquote>
          </article>
        ))}
        {material && <MaterialPreview material={material} selectedCitation={selectedCitation} onSelectCitation={onSelectCitation} />}
      </section>
    </div>
  </section>;
}

export default function PrecheckReviewWorkspace() {
  const [config, setConfig] = useState<Config>({ max_material_chars: DEFAULT_MAX_MATERIAL_CHARS, model: "" });
  const [maxMaterialChars, setMaxMaterialChars] = useState(DEFAULT_MAX_MATERIAL_CHARS);
  const [ruleSets, setRuleSets] = useState<RuleSetVersion[]>([]);
  const [domains, setDomains] = useState<DomainConfig[]>([]);
  const [ruleKey, setRuleKey] = useState(() => localStorage.getItem(RULE_KEY) || "");
  const [rulesLoading, setRulesLoading] = useState(true);
  const [ruleError, setRuleError] = useState("");
  const [ruleImportBusy, setRuleImportBusy] = useState(false);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [material, setMaterial] = useState<Material | null>(null);
  const [materialBusy, setMaterialBusy] = useState(false);
  const [materialError, setMaterialError] = useState("");
  const [event, setEvent] = useState("campus");
  const [applicant, setApplicant] = useState("student");
  const [review, setReview] = useState<Review | null>(null);
  const [reviewBusy, setReviewBusy] = useState(false);
  const [reviewError, setReviewError] = useState("");
  const [reviewedDraft, setReviewedDraft] = useState("");
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [selectedRule, setSelectedRule] = useState<string | null>(null);
  const [selectedCitation, setSelectedCitation] = useState<Citation | null>(null);
  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [tasksTotal, setTasksTotal] = useState(0);
  const [tasksLoading, setTasksLoading] = useState(true);
  const [taskError, setTaskError] = useState("");
  const [taskMessage, setTaskMessage] = useState("");
  const [taskQuery, setTaskQuery] = useState("");
  const [taskStatus, setTaskStatus] = useState("");
  const [taskScope, setTaskScope] = useState<TaskScope>("active");
  const [taskActionId, setTaskActionId] = useState("");
  const [taskRefreshTick, setTaskRefreshTick] = useState(0);
  const ruleInput = useRef<HTMLInputElement | null>(null);
  const materialInput = useRef<HTMLInputElement | null>(null);

  const selectedRuleSet = ruleSets.find(row => keyOf(row) === ruleKey) || null;
  const domainConfig = domains.find(row => row.key === (selectedRuleSet?.domain || "activity_registration"))
    || domains.find(row => row.key === "activity_registration") || null;
  const domainLabel = (key?: string) => domains.find(row => row.key === key)?.label || (key === "invoice" ? "发票" : "活动报名");
  const materialChars = material?.total_chars ?? 0;
  const limit = describeLimit(materialChars, maxMaterialChars);
  const overLimit = limit.overLimit;
  const shownSteps = review?.steps ?? (reviewBusy ? {
    lookup: { status: "running", attempts: 1 },
    extract: { status: "pending", attempts: 0 },
    validate: { status: "pending", attempts: 0 },
    draft: { status: "pending", attempts: 0 },
  } : null);
  const doneCount = STEP_LABELS.filter(([name]) => shownSteps?.[name]?.status === "succeeded").length;
  const busy = reviewBusy || materialBusy || ruleImportBusy || confirmBusy;
  const gate = confirmGate(review, reviewedDraft);
  const hasRunningTasks = reviewBusy || tasks.some(task => task.status === "running" || task.status === "pending");
  const refreshTasks = () => setTaskRefreshTick(value => value + 1);

  useEffect(() => {
    const controller = new AbortController();
    void requestJson<Config>("/api/precheck/reviews/config", { signal: controller.signal })
      .then(data => {
        if (controller.signal.aborted) return;
        setConfig(data);
        if (Number.isFinite(data.max_material_chars)) setMaxMaterialChars(data.max_material_chars);
      })
      .catch(() => {});
    void requestJson<{ domains?: DomainConfig[] }>("/api/precheck/rule-authoring/domains", { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setDomains(data.domains ?? []); })
      .catch(() => {});
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!domainConfig) return;
    if (!domainConfig.material_events.includes(event) && domainConfig.material_events.length) {
      setEvent(domainConfig.material_events[0]);
    }
    if (!domainConfig.material_scopes.includes(applicant) && domainConfig.material_scopes.length) {
      setApplicant(domainConfig.material_scopes[0]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [domainConfig?.key]);

  async function loadRuleSets(preferred?: string) {
    setRulesLoading(true);
    try {
      const data = await requestJson<{ rule_sets?: RuleSetVersion[] }>("/api/precheck/rule-sets");
      const rows = data.rule_sets ?? [];
      setRuleSets(rows);
      const saved = preferred ?? ruleKey ?? localStorage.getItem(RULE_KEY) ?? "";
      const match = rows.find(row => keyOf(row) === saved) || rows.find(row => row.active) || rows[0] || null;
      const nextKey = match ? keyOf(match) : "";
      setRuleKey(nextKey);
      if (nextKey) localStorage.setItem(RULE_KEY, nextKey); else localStorage.removeItem(RULE_KEY);
      setRuleError("");
    } catch (err) {
      setRuleError((err as Error).message);
    } finally {
      setRulesLoading(false);
    }
  }

  useEffect(() => {
    void loadRuleSets();
    const controller = new AbortController();
    let active = true;
    async function restore() {
      const storedReview = localStorage.getItem(REVIEW_KEY);
      const storedMaterial = localStorage.getItem(MATERIAL_KEY);
      if (storedReview) {
        try {
          const value = await requestJson<Review>(`/api/precheck/reviews/${encodeURIComponent(storedReview)}`, { signal: controller.signal });
          if (!active) return;
          setReview(value);
          setReviewedDraft(value.draft?.draft_id && value.status === "completed" ? value.draft.draft_id : "");
          setEvent(value.event);
          setApplicant(value.applicant);
          const restoredKey = `${value.rule_set_id}@@${value.rule_set_version}`;
          setRuleKey(restoredKey);
          localStorage.setItem(RULE_KEY, restoredKey);
          await loadMaterial(value.material_id, controller.signal, active);
          return;
        } catch (err) {
          if (!active || controller.signal.aborted) return;
          const apiError = err as ApiError;
          if (apiError.status === 404) {
            localStorage.removeItem(REVIEW_KEY);
            setReviewError("上次的预审任务已不存在，请重新上传材料运行。");
          } else {
            setReviewError(apiError.message);
          }
        }
      }
      if (storedMaterial) await loadMaterial(storedMaterial, controller.signal, active);
    }
    async function loadMaterial(id: string, signal: AbortSignal, isActive: boolean) {
      try {
        const value = await requestJson<Material>(`/api/precheck/materials/${encodeURIComponent(id)}`, { signal });
        if (isActive) setMaterial(value);
      } catch (err) {
        if (isActive && (err as ApiError).status === 404) localStorage.removeItem(MATERIAL_KEY);
      }
    }
    void restore();
    return () => { active = false; controller.abort(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function load() {
      setTasksLoading(true);
      try {
        const params = new URLSearchParams({ limit: "50" });
        if (taskStatus) params.set("status", taskStatus);
        if (taskQuery.trim()) params.set("q", taskQuery.trim());
        if (taskScope === "archived") params.set("archived_only", "true");
        if (taskScope === "all") params.set("include_archived", "true");
        const data = await requestJson<{ reviews: TaskSummary[]; total: number }>(
          `/api/precheck/reviews?${params.toString()}`, { signal: controller.signal }
        );
        if (!active) return;
        setTasks(data.reviews ?? []);
        setTasksTotal(data.total ?? 0);
      } catch (err) {
        if (active && (err as Error).name !== "AbortError") setTaskError((err as Error).message);
      } finally {
        if (active) setTasksLoading(false);
      }
    }
    void load();
    return () => { active = false; controller.abort(); };
  }, [taskQuery, taskStatus, taskScope, taskRefreshTick]);

  useEffect(() => {
    if (!hasRunningTasks) return;
    const timer = setInterval(() => setTaskRefreshTick(value => value + 1), 1500);
    return () => clearInterval(timer);
  }, [hasRunningTasks]);

  async function loadTaskMaterial(materialId: string) {
    try {
      const value = await requestJson<Material>(`/api/precheck/materials/${encodeURIComponent(materialId)}`);
      setMaterial(value);
      localStorage.setItem(MATERIAL_KEY, materialId);
    } catch {
      setMaterial(null);
    }
  }

  function adoptReview(value: Review) {
    setReview(value);
    setEvent(value.event);
    setApplicant(value.applicant);
    setReviewedDraft(value.status === "completed" && value.draft?.draft_id ? value.draft.draft_id : "");
    setSelectedRule(null);
    setSelectedCitation(null);
    localStorage.setItem(REVIEW_KEY, value.review_id);
    localStorage.setItem(RULE_KEY, `${value.rule_set_id}@@${value.rule_set_version}`);
    setRuleKey(`${value.rule_set_id}@@${value.rule_set_version}`);
  }

  async function viewTask(task: TaskSummary) {
    if (taskActionId) return;
    setTaskActionId(task.review_id);
    setTaskError("");
    try {
      const value = await requestJson<Review>(`/api/precheck/reviews/${encodeURIComponent(task.review_id)}`);
      adoptReview(value);
      await loadTaskMaterial(value.material_id);
      setTaskMessage("");
    } catch (err) {
      setTaskError((err as Error).message);
    } finally {
      setTaskActionId("");
    }
  }

  async function cancelTask(task: TaskSummary) {
    if (taskActionId) return;
    setTaskActionId(task.review_id);
    setTaskError("");
    try {
      const value = await requestJson<Review>(`/api/precheck/reviews/${encodeURIComponent(task.review_id)}/cancel`, { method: "POST" });
      if (review?.review_id === value.review_id) adoptReview(value);
      setTaskMessage("任务已取消，不会继续写入草稿。");
      refreshTasks();
    } catch (err) {
      setTaskError((err as Error).message);
    } finally {
      setTaskActionId("");
    }
  }

  async function retryTask(task: TaskSummary) {
    if (taskActionId) return;
    setTaskActionId(task.review_id);
    setTaskError("");
    setTaskMessage("");
    try {
      const value = await requestJson<Review>(`/api/precheck/reviews/${encodeURIComponent(task.review_id)}/retry`, { method: "POST" });
      adoptReview(value);
      await loadTaskMaterial(value.material_id);
      if (value.status === "failed") {
        setTaskError(`重试失败：${value.error?.message || "任务仍未完成"}`);
      } else if (value.status === "cancelled") {
        setTaskMessage("任务已取消。");
      } else {
        setTaskMessage("已从失败步骤继续执行，成功步骤未重复调用模型。");
      }
      refreshTasks();
    } catch (err) {
      setTaskError((err as Error).message);
      refreshTasks();
    } finally {
      setTaskActionId("");
    }
  }

  async function archiveTask(task: TaskSummary, archived: boolean) {
    if (taskActionId) return;
    setTaskActionId(task.review_id);
    setTaskError("");
    try {
      const value = await requestJson<Review>(`/api/precheck/reviews/${encodeURIComponent(task.review_id)}/${archived ? "archive" : "unarchive"}`, { method: "POST" });
      if (review?.review_id === value.review_id) setReview(value);
      setTaskMessage(archived ? "任务已归档，仍可通过“已归档”筛选回查。" : "任务已取消归档。");
      refreshTasks();
    } catch (err) {
      setTaskError((err as Error).message);
    } finally {
      setTaskActionId("");
    }
  }

  async function deleteTask(task: TaskSummary) {
    if (taskActionId) return;
    if (!window.confirm(`确定删除任务 ${task.review_id.slice(0, 8)}…？删除后该任务的草稿和确认记录不可恢复，其他任务不受影响。`)) return;
    setTaskActionId(task.review_id);
    setTaskError("");
    try {
      await requestJson(`/api/precheck/reviews/${encodeURIComponent(task.review_id)}`, { method: "DELETE" });
      if (review?.review_id === task.review_id) {
        setReview(null);
        setReviewedDraft("");
        localStorage.removeItem(REVIEW_KEY);
      }
      setTaskMessage("任务已删除。");
      refreshTasks();
    } catch (err) {
      setTaskError((err as Error).message);
    } finally {
      setTaskActionId("");
    }
  }

  async function cleanupTasks() {
    if (taskActionId) return;
    const days = config.retention_days ?? 30;
    if (!window.confirm(`将清理超过 ${days} 天的失败、已取消或已归档任务；未归档草稿和已确认任务会保留。继续？`)) return;
    setTaskActionId("cleanup");
    setTaskError("");
    try {
      const result = await requestJson<{ deleted: number; matched: number }>("/api/precheck/reviews/cleanup", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ older_than_days: days, dry_run: false }),
      });
      if (review) {
        const current = await requestJson<Review>(`/api/precheck/reviews/${encodeURIComponent(review.review_id)}`).catch(() => null);
        if (!current) {
          setReview(null);
          setReviewedDraft("");
          localStorage.removeItem(REVIEW_KEY);
        }
      }
      setTaskMessage(`已清理 ${result.deleted} 条过期任务（匹配 ${result.matched} 条）。`);
      refreshTasks();
    } catch (err) {
      setTaskError((err as Error).message);
    } finally {
      setTaskActionId("");
    }
  }

  async function handleRuleFile(file?: File) {
    if (!file || ruleImportBusy) return;
    setRuleImportBusy(true);
    setRuleError("");
    try {
      const text = await file.text();
      const imported = await requestJson<{ rule_set_id: string; version: string }>("/api/precheck/rule-sets", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: text,
      });
      await loadRuleSets(`${imported.rule_set_id}@@${imported.version}`);
    } catch (err) {
      setRuleError((err as Error).message || "规则集导入失败");
    } finally {
      setRuleImportBusy(false);
      if (ruleInput.current) ruleInput.current.value = "";
    }
  }

  async function uploadMaterial() {
    if (!selectedFiles.length || materialBusy) {
      if (!selectedFiles.length) setMaterialError("请选择至少一个材料文件。");
      return;
    }
    setMaterialBusy(true);
    setMaterialError("");
    setMaterial(null);
    try {
      const form = new FormData();
      for (const file of selectedFiles) form.append("files", file, file.name);
      const data = await requestJson<Material>("/api/precheck/materials", { method: "POST", body: form });
      setMaterial(data);
      localStorage.setItem(MATERIAL_KEY, data.material_id);
      setSelectedFiles([]);
      if (materialInput.current) materialInput.current.value = "";
    } catch (err) {
      setMaterialError((err as Error).message || "材料上传或解析失败");
    } finally {
      setMaterialBusy(false);
    }
  }

  async function startReview() {
    if (busy) return;
    if (!selectedRuleSet) { setReviewError("请先选择或导入一个规则集版本。"); return; }
    if (!material) { setReviewError("请先上传材料并等待解析完成。"); return; }
    if (overLimit) { setReviewError(limit.message); return; }
    const auditEvent = domainConfig?.material_events.includes(event) ? event
      : (domainConfig?.material_events[0] || event);
    const auditApplicant = domainConfig?.material_scopes.includes(applicant) ? applicant
      : (domainConfig?.material_scopes[0] || applicant);
    if (auditEvent !== event) setEvent(auditEvent);
    if (auditApplicant !== applicant) setApplicant(auditApplicant);
    setReviewBusy(true);
    setReviewError("");
    setReview(null);
    localStorage.removeItem(REVIEW_KEY);
    setReviewedDraft("");
    setSelectedRule(null);
    setSelectedCitation(null);
    try {
      const created = await requestJson<Review>("/api/precheck/reviews", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          material_id: material.material_id, rule_set_id: selectedRuleSet.rule_set_id,
          version: selectedRuleSet.version, event: auditEvent, applicant: auditApplicant,
        }),
      });
      setReview(created);
      setReviewBusy(false);
      localStorage.setItem(REVIEW_KEY, created.review_id);
      localStorage.setItem(MATERIAL_KEY, material.material_id);
      localStorage.setItem(RULE_KEY, keyOf(selectedRuleSet));
    } catch (err) {
      const apiError = err as ApiError;
      const detail = apiError.body?.detail as Record<string, unknown> | undefined;
      const failedId = typeof detail?.review_id === "string" ? detail.review_id : "";
      setReviewError(apiError.message || "预审失败，未生成草稿");
      if (failedId) {
        try {
          const failed = await requestJson<Review>(`/api/precheck/reviews/${encodeURIComponent(failedId)}`);
          setReview(failed);
          localStorage.setItem(REVIEW_KEY, failed.review_id);
        } catch { /* keep the original actionable error */ }
      }
    } finally {
      setReviewBusy(false);
      refreshTasks();
    }
  }

  async function confirmReview() {
    if (!review?.draft || !gate.allowed || confirmBusy) return;
    setConfirmBusy(true);
    setReviewError("");
    try {
      const updated = await requestJson<Review>(`/api/precheck/reviews/${encodeURIComponent(review.review_id)}/confirm`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ draft_id: review.draft.draft_id }),
      });
      setReview(updated);
      setReviewedDraft(updated.draft?.draft_id ?? "");
      refreshTasks();
    } catch (err) {
      setReviewError((err as Error).message || "确认失败，请重新核对当前草稿");
    } finally {
      setConfirmBusy(false);
    }
  }

  function onRuleChange(value: string) {
    setRuleKey(value);
    localStorage.setItem(RULE_KEY, value);
  }

  function onFilesSelected(event: ChangeEvent<HTMLInputElement>) {
    setSelectedFiles(Array.from(event.target.files ?? []));
    setMaterialError("");
  }

  return <section className="precheck-workspace" aria-label="材料预审工作台">
    <div className="precheck-studio-left">
      <div className="precheck-meta">
        <span>模型：<strong>{config.model || review?.model || "未配置"}</strong></span>
        <span>材料上限：<strong>{maxMaterialChars} 字</strong></span>
        {config.num_ctx && <span>上下文：<strong>{config.num_ctx} tokens</strong></span>}
        {selectedRuleSet && <span>规则集：<strong>{selectedRuleSet.rule_set_id}@{selectedRuleSet.version}</strong> · {domainLabel(selectedRuleSet.domain)}</span>}
      </div>
      <div className="precheck-setup-grid">
        <section className="precheck-card" aria-labelledby="precheck-ruleset-title">
          <div className="precheck-section-heading">
            <h2 id="precheck-ruleset-title">1. 规则集版本</h2>
            <input ref={ruleInput} type="file" accept=".json,application/json" hidden aria-label="规则集 JSON 文件"
              onChange={event => void handleRuleFile(event.target.files?.[0])} />
            <Button size="small" loading={ruleImportBusy} disabled={busy} onClick={() => ruleInput.current?.click()}>导入规则集 JSON</Button>
          </div>
          {rulesLoading ? <p className="precheck-note">正在读取规则集版本…</p> : ruleSets.length === 0 ? (
            <Alert type="warning" showIcon message="规则库还没有冻结版本，请先点击“导入规则集 JSON”导入公开示例规则集。" />
          ) : (
            <Select aria-label="选择规则集版本" value={ruleKey || undefined} disabled={busy} onChange={onRuleChange}
              placeholder="选择规则集版本" style={{ width: "100%" }}
              options={ruleSets.map(row => ({
                value: keyOf(row),
                label: `[${domainLabel(row.domain)}] ${row.title} · ${row.rule_set_id}@${row.version}${row.active ? " · 当前版本" : ""}`,
              }))} />
          )}
          {selectedRuleSet && <p className="precheck-note">已选：{selectedRuleSet.title} · 版本 {selectedRuleSet.version} · 快照 {selectedRuleSet.snapshot_sha256.slice(0, 12)}…</p>}
          {ruleError && <Alert type="error" showIcon message={ruleError} />}
        </section>

        <section className="precheck-card" aria-labelledby="precheck-material-title">
          <div className="precheck-section-heading">
            <h2 id="precheck-material-title">2. 材料上传与来源块</h2>
          </div>
          <input ref={materialInput} id="precheck-material-files" type="file" multiple accept={ACCEPT} hidden
            aria-label="选择材料文件" onChange={onFilesSelected} />
          <div className="precheck-upload-row">
            <Button disabled={busy} onClick={() => materialInput.current?.click()}>选择材料文件</Button>
            <Button type="primary" loading={materialBusy} disabled={busy || selectedFiles.length === 0} onClick={() => void uploadMaterial()}>上传并解析</Button>
            <span className="precheck-note">{selectedFiles.length > 0 ? `已选 ${selectedFiles.length} 个：${selectedFiles.map(file => file.name).join("、")}` : "支持多文件，单份材料最多 5 个文件。"}</span>
          </div>
          {materialError && <Alert type="error" showIcon message={materialError} />}
          {material && (
            <div className="precheck-material-summary">
              <p className="precheck-note">
                已解析 {material.files.length} 个文件 · 共 {material.total_chars} 字 · {material.blocks.length} 个文本块 · 材料 ID {material.material_id.slice(0, 12)}…
              </p>
              <MaterialLimitBanner totalChars={material.total_chars} maxChars={maxMaterialChars} />
            </div>
          )}
        </section>
      </div>

      <form className="precheck-run-form" onSubmit={event => { event.preventDefault(); void startReview(); }}>
        <div className="precheck-fields">
          <label>{domainConfig?.key === "invoice" ? "场景范围" : "活动类型"}
            <Select aria-label="场景或活动类型" id="review-event" value={event} disabled={busy} onChange={setEvent}
              options={(domainConfig?.material_events || Object.keys(EVENTS)).map(value => ({
                value, label: domainConfig?.events[value] || EVENTS[value] || value,
              }))} />
          </label>
          <label>{domainConfig?.key === "invoice" ? "人群范围" : "报名人类型"}
            <Select aria-label="人群或报名人类型" id="review-applicant" value={applicant} disabled={busy} onChange={setApplicant}
              options={(domainConfig?.material_scopes || Object.keys(APPLICANTS)).map(value => ({
                value, label: domainConfig?.scopes[value] || APPLICANTS[value] || value,
              }))} />
          </label>
        </div>
        <div className="precheck-actions">
          <Button type="primary" htmlType="submit" loading={reviewBusy} disabled={busy || !selectedRuleSet || !material || overLimit || !material.files.length}>
            开始预审
          </Button>
          {review?.status === "failed" && (
            <Button disabled={busy || !selectedRuleSet || !material || overLimit} onClick={() => void startReview()}>重新预审</Button>
          )}
          <span className="precheck-note">只需上传材料；模型抽取事实后由代码按冻结规则集判定，不自动通过。</span>
        </div>
        {reviewError && <Alert type="error" showIcon role="alert" message={reviewError} />}
      </form>

      {material && !(review && review.draft) && (
        <MaterialPreview material={material} selectedCitation={selectedCitation} onSelectCitation={setSelectedCitation} />
      )}

      {review && (
        <section className="precheck-progress precheck-progress-inline" aria-labelledby="review-progress-title">
          <div className="precheck-section-heading">
            <h2 id="review-progress-title">四步执行进度</h2>
            <StepStatusTag status={review.status} />
          </div>
          <Progress percent={Math.round(100 * doneCount / STEP_LABELS.length)} size="small" showInfo={false}
            status={review.status === "failed" ? "exception" : "normal"} />
          <Steps
            direction="vertical"
            size="small"
            items={STEP_LABELS.map(([name, label]) => {
              const step = shownSteps?.[name];
              return {
                title: <span className="step-title"><b>{label}</b><span className="step-state">
                  {STATUS_LABELS[step?.status ?? "pending"] || step?.status}
                  {step?.error && ` · ${STEP_ERRORS[step.error] || step.error}`}
                  <small>{step?.attempts ?? 0} 次</small>
                </span></span>,
                status: stepStatus(step?.status),
              };
            })}
          />
          <p className="precheck-task">任务 ID：{review.review_id} · 创建时间：{new Date(review.created_at).toLocaleString()}</p>
          {review.status === "failed" && review.error && (
            <Alert type="error" showIcon message={`预审失败：${review.error.message}（${review.error.code}）。可点击“重新预审”生成新草稿。`} />
          )}
        </section>
      )}
    </div>

    <div className="precheck-studio-right">
      {review && review.draft && (
        <DraftReviewPanel
          review={review}
          material={material}
          reviewedDraft={reviewedDraft}
          confirmBusy={confirmBusy}
          selectedRule={selectedRule}
          selectedCitation={selectedCitation}
          eventLabel={domainConfig?.events[review.event] || EVENTS[review.event] || review.event}
          applicantLabel={domainConfig?.scopes[review.applicant] || APPLICANTS[review.applicant] || review.applicant}
          onReviewedChange={checked => setReviewedDraft(checked && review.draft ? review.draft.draft_id : "")}
          onConfirm={() => void confirmReview()}
          onSelectRule={setSelectedRule}
          onSelectCitation={setSelectedCitation}
        />
      )}
      {review && !review.draft && review.status === "failed" && (
        <Alert type="warning" showIcon message="本次没有生成草稿。请查看左侧失败原因，修正材料或规则集后点击“重新预审”，或在任务列表点击“重试”。" />
      )}
      {review && !review.draft && review.status === "cancelled" && (
        <Alert type="info" showIcon message="任务已取消，未生成草稿。可在任务列表点击“重试”从取消步骤继续。" />
      )}
    </div>

    <section className="precheck-tasks" aria-label="预审任务管理">
      <div className="precheck-section-heading">
        <h2>预审任务管理</h2>
        <div className="precheck-task-tools">
          <Button size="small" disabled={tasksLoading} onClick={refreshTasks}>刷新任务</Button>
          <Button size="small" disabled={Boolean(taskActionId)} onClick={() => void cleanupTasks()}>清理过期任务</Button>
        </div>
      </div>
      <p className="precheck-note">
        保留策略：默认 {config.retention_days ?? 30} 天；清理只删除超期的失败、已取消或已归档任务，未归档草稿和已确认任务保留。任务执行期间可在此取消，中断或失败后可重试；同一任务并发重试只会启动一次模型调用。
      </p>
      <div className="precheck-task-filters">
        <Input aria-label="搜索预审任务" placeholder="搜索任务 ID、材料、规则或字段值" allowClear
          value={taskQuery} onChange={event => setTaskQuery(event.target.value)} />
        <Select aria-label="筛选任务状态" value={taskStatus} onChange={setTaskStatus}
          options={[
            { value: "", label: "全部状态" },
            { value: "running", label: "执行中" },
            { value: "draft_ready", label: "草稿待核对" },
            { value: "completed", label: "已确认" },
            { value: "failed", label: "失败" },
            { value: "cancelled", label: "已取消" },
          ]} />
        <Select aria-label="筛选归档范围" value={taskScope} onChange={value => setTaskScope(value as TaskScope)}
          options={[
            { value: "active", label: "未归档" },
            { value: "archived", label: "已归档" },
            { value: "all", label: "全部（含归档）" },
          ]} />
        <span className="precheck-note">共 {tasksTotal} 条</span>
      </div>
      {taskError && <Alert type="error" showIcon role="alert" message={taskError} />}
      {taskMessage && <Alert type="success" showIcon message={taskMessage} />}
      <Table<TaskSummary>
        className="precheck-task-table"
        size="small"
        rowKey="review_id"
        loading={tasksLoading}
        dataSource={tasks}
        pagination={{ pageSize: 5, hideOnSinglePage: tasks.length <= 5 }}
        scroll={{ x: 860 }}
        locale={{ emptyText: "没有符合条件的预审任务" }}
        columns={[
          {
            title: "状态", width: 140,
            render: (_, task) => <div className="precheck-task-status">
              <Tag color={task.status === "completed" ? "green" : task.status === "failed" ? "red"
                : task.status === "draft_ready" ? "blue" : task.status === "running" ? "processing"
                  : task.status === "cancelled" ? "orange" : "default"}>{TASK_STATUS_LABELS[task.status] || task.status}</Tag>
              {task.archived && <Tag>已归档</Tag>}
            </div>,
          },
          {
            title: "任务 / 材料 / 规则", render: (_, task) => <div className="precheck-task-meta">
              <strong>{task.review_id.slice(0, 8)}…</strong>
              <span>{(task.material_id || "").slice(0, 10)}… · {task.rule_set_id}@{task.rule_set_version}</span>
            </div>,
          },
          {
            title: "结果 / 错误",
            render: (_, task) => task.confirmed_at ? `已确认 ${new Date(task.confirmed_at).toLocaleString()}`
              : task.error_code ? `${task.error_code}：${task.error_message || ""}`
                : task.blocking && task.blocking.length > 0 ? `阻断字段：${task.blocking.join("、")}` : "—",
          },
          {
            title: "更新时间", width: 160,
            render: (_, task) => task.updated_at || task.created_at ? new Date(task.updated_at || task.created_at || "").toLocaleString() : "—",
          },
          {
            title: "操作", width: 270,
            render: (_, task) => {
              const working = taskActionId === task.review_id;
              const flags = taskActionFlags(task);
              return <div className="precheck-task-actions">
                <Button size="small" disabled={Boolean(taskActionId)} onClick={() => void viewTask(task)}>查看</Button>
                {flags.canCancel && (
                  <Button size="small" danger loading={working && taskActionId !== "cleanup"} disabled={Boolean(taskActionId) && !working} onClick={() => void cancelTask(task)}>取消</Button>
                )}
                {flags.canRetry && (
                  <Button size="small" type="primary" loading={working && taskActionId !== "cleanup"} disabled={Boolean(taskActionId) && !working} onClick={() => void retryTask(task)}>重试</Button>
                )}
                {flags.canUnarchive ? (
                  <Button size="small" disabled={Boolean(taskActionId)} onClick={() => void archiveTask(task, false)}>取消归档</Button>
                ) : flags.canArchive ? (
                  <Button size="small" disabled={Boolean(taskActionId)} onClick={() => void archiveTask(task, true)}>归档</Button>
                ) : null}
                <Button size="small" danger disabled={Boolean(taskActionId) || !flags.canDelete} onClick={() => void deleteTask(task)}>删除</Button>
              </div>;
            },
          },
        ]}
      />
    </section>
  </section>;
}
