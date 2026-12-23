import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Checkbox, Descriptions, Input, InputNumber, Select, Spin, Table, Tag } from "antd";
import type { DomainConfig, RuleSetVersion } from "./PrecheckReviewWorkspace";
import "./rule-authoring.css";

type Constraint = {
  format?: string; min?: number; max?: number;
  left?: string; operator?: string; right?: string[]; tolerance?: number;
} | null;
type Rule = {
  id: string;
  field: string;
  event: string;
  scope: string;
  kind: string;
  constraint: Constraint;
  exception_of: string | null;
  evidence: string[];
};
type Issue = { id: string; kind: string; question: string; evidence: string[]; related_rules: string[] };
type Coverage = { paragraph_id: string; kind: string; target_ids: string[]; reason: string };
type Draft = {
  id: string;
  version: string;
  title: string;
  source: string;
  rules: Rule[];
  issues: Issue[];
  coverage: Coverage[];
};
type Message = { message_id?: number; role: string; content: string; created_at?: string };
type Revision = {
  revision: number;
  kind: string;
  draft: Draft | null;
  contract: unknown;
  extraction: { model?: string | null; prompt_version?: string; elapsed_ms?: number; error?: string | null; raw?: string; note?: string } | null;
  base_revision: number | null;
  note: string | null;
  ok: boolean;
  created_at: string;
};
type Publication = {
  publication_id: string;
  revision: number;
  draft_sha: string;
  rule_set_id: string;
  version: string;
  snapshot_sha256: string;
  created_at: string;
};
type Session = {
  id: string;
  rule_set_id: string;
  domain: string;
  domain_config: DomainConfig;
  source: string;
  title: string;
  status: string;
  model: string;
  error: string | null;
  source_chars?: number;
  messages: Message[];
  revisions: Revision[];
  publications: Publication[];
  latest_revision: number | null;
  latest_draft_sha: string | null;
  latest_ok: boolean;
  needs_publish: boolean;
  latest_published: boolean;
  next_version: string;
  latest_publication: Publication | null;
};
type SessionSummary = {
  id: string;
  rule_set_id: string;
  title: string;
  status: string;
  updated_at: string;
  latest_revision: number | null;
  latest_version: string | null;
};

const STORAGE_KEY = "local-agent.precheck-rule-authoring.v1";
const ACTIVITY_DOMAIN: DomainConfig = {
  key: "activity_registration", label: "活动报名材料",
  fields: ["申请人姓名", "联系人邮箱", "手机号", "年龄"],
  field_labels: { "申请人姓名": "申请人姓名", "联系人邮箱": "联系人邮箱", "手机号": "手机号", "年龄": "年龄" },
  events: { all: "全部活动", campus: "校园交流会", community: "社区志愿活动", lecture: "公开讲座" },
  material_events: ["campus", "community", "lecture"],
  scopes: { all: "所有人", student: "学生", staff: "工作人员" },
  material_scopes: ["student", "staff"],
  kinds: ["required", "optional", "format", "length", "range"],
  kind_labels: { required: "必填", optional: "选填", format: "格式", length: "长度", range: "范围" },
  formats_by_field: { "联系人邮箱": ["email"], "手机号": ["phone_cn"] },
  format_labels: { email: "邮箱格式", phone_cn: "中国大陆手机号" },
  numeric_fields: ["年龄"],
};
const ISSUE_LABELS: Record<string, string> = { ambiguity: "歧义", conflict: "冲突", unsupported: "暂不支持" };
const COVERAGE_LABELS: Record<string, string> = { rule: "规则", issue: "问题", mixed: "规则与问题", background: "背景", excluded: "排除" };
const STATUS_LABELS: Record<string, string> = {
  chatting: "对话中", drafting: "生成中", draft: "草稿待发布", published: "已发布", failed: "失败",
};
const ERRORS: Record<string, string> = {
  invalid_json: "模型输出不是完整 JSON",
  invalid_keys: "字段缺失或包含未定义字段",
  invalid_type: "字段类型不正确",
  invalid_text: "文本为空或超长",
  invalid_count: "数组数量不符合要求",
  invalid_constraint: "规则约束不合法",
  unsupported_value: "包含当前不支持的字段或取值",
  invalid_exception: "例外引用不合法",
  unknown_paragraph: "引用不存在的原文段落",
  evidence_mismatch: "规则依据与原文对账不一致",
  coverage_gap: "原文存在未对账段落",
  duplicate_id: "编号重复",
  timeout: "模型超时",
  model_error: "本地模型调用失败",
};

function pretty(value: unknown) { return JSON.stringify(value, null, 2); }

function errorText(body: unknown, fallback: string) {
  if (body && typeof body === "object") {
    const row = body as Record<string, unknown>;
    if (typeof row.message === "string" && row.message) {
      const detail = row.detail as Record<string, unknown> | undefined;
      if (detail && typeof detail.path === "string" && typeof detail.message === "string") {
        return `${row.message}（${detail.path}：${detail.message}）`;
      }
      return row.message;
    }
    if (typeof row.detail === "string" && row.detail) return row.detail;
  }
  return fallback;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  const body = await response.json().catch(() => null) as Record<string, unknown> | null;
  if (!response.ok) {
    throw new Error(errorText(body, `请求失败（${response.status}）`));
  }
  return body as T;
}

export function defaultConstraint(kind: string, field: string,
  formatsByField?: Record<string, string[]>): Constraint {
  if (kind === "required" || kind === "optional") return null;
  if (kind === "format") {
    const formats = formatsByField?.[field];
    const fallback = field === "手机号" ? "phone_cn" : field === "开票日期" ? "date_iso" : field === "发票号码" ? "invoice_no" : "email";
    return { format: formats?.[0] || fallback };
  }
  if (kind === "length") return { min: 1, max: 100 };
  if (kind === "range") return { min: 16, max: 120 };
  if (kind === "formula") return { left: field, operator: "sum", right: [], tolerance: 0.01 };
  return null;
}

export function draftIsStale(session: Session | null, draft: Draft | null) {
  return Boolean(session && draft && draft.source !== session.source);
}

export function publishGate(params: {
  session: Session | null;
  draft: Draft | null;
  checked: boolean;
  dirty: boolean;
}) {
  const { session, draft, checked, dirty } = params;
  if (!session || !draft) return { allowed: false, message: "请先生成规则草稿" };
  if (!session.latest_ok) return { allowed: false, message: "最新修订未通过结构校验，不能发布" };
  if (draftIsStale(session, draft)) return { allowed: false, message: "需求原文已更新，请重新生成草稿" };
  if (dirty) return { allowed: false, message: "有未保存修改，请先保存为新修订" };
  if (!session.needs_publish) return { allowed: false, message: "当前修订已发布，无需重复发布" };
  if (!checked) return { allowed: false, message: "请先勾选“我已核对规则、问题与原文依据”" };
  return { allowed: true, message: `将冻结为 ${session.rule_set_id}@${session.next_version}，发布后可在材料预审中选择` };
}

function revisionError(revision: Revision | undefined) {
  if (!revision || revision.ok) return "";
  const code = revision.extraction?.error || "invalid_output";
  const contract = revision.contract as Record<string, unknown> | undefined;
  const path = typeof contract?.path === "string" ? contract.path : "";
  const message = typeof contract?.message === "string" ? contract.message : "";
  const base = ERRORS[code] || code;
  return path ? `${base}（${path}${message ? `：${message}` : ""}）` : base;
}

function statusColor(status: string) {
  if (status === "published") return "green";
  if (status === "failed") return "red";
  if (status === "draft") return "blue";
  return "default";
}

function ParagraphPreview({ source }: { source: string }) {
  const rows = useMemo(() => source.split(/\r?\n/).map((text, index) => ({
    id: `P${index + 1}`, text, blank: !text.trim(),
  })).filter(row => !row.blank), [source]);
  return <ol className="ra-paragraphs">{rows.map(row => (
    <li key={row.id}><b>{row.id}</b><span>{row.text}</span></li>
  ))}</ol>;
}

export default function RuleAuthoringWorkspace({ onGoReview }: { onGoReview?: () => void }) {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [session, setSession] = useState<Session | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [ruleSets, setRuleSets] = useState<RuleSetVersion[]>([]);
  const [domains, setDomains] = useState<DomainConfig[]>([ACTIVITY_DOMAIN]);
  const [newDomain, setNewDomain] = useState("activity_registration");
  const [newMessage, setNewMessage] = useState("");
  const [message, setMessage] = useState("");
  const [sourceText, setSourceText] = useState("");
  const [editingSource, setEditingSource] = useState(false);
  const [jsonMode, setJsonMode] = useState(false);
  const [jsonText, setJsonText] = useState("");
  const [note, setNote] = useState("");
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [activating, setActivating] = useState("");
  const messageEnd = useRef<HTMLDivElement | null>(null);

  const latest = session?.revisions[session.revisions.length - 1];
  const dirty = useMemo(() => {
    const current = draft ? pretty(draft) : "";
    const stored = latest?.draft ? pretty(latest.draft) : "";
    return Boolean(draft && latest?.draft && current !== stored);
  }, [draft, latest]);
  const stale = draftIsStale(session, draft);
  const gate = publishGate({ session, draft, checked, dirty });
  const rules = draft?.rules ?? [];
  const issues = draft?.issues ?? [];
  const coverage = draft?.coverage ?? [];

  function adopt(value: Session) {
    setSession(value);
    const last = value.revisions[value.revisions.length - 1];
    const nextDraft = last?.draft ? JSON.parse(pretty(last.draft)) as Draft : null;
    setDraft(nextDraft);
    setJsonText(nextDraft ? pretty(nextDraft) : "");
    setJsonMode(false);
    setChecked(false);
    setNote("");
    setSourceText(value.source);
    setEditingSource(false);
    localStorage.setItem(STORAGE_KEY, value.id);
  }

  async function loadSessions(preferred?: string) {
    const list = await requestJson<{ sessions?: SessionSummary[] }>("/api/precheck/rule-authoring/sessions");
    const rows = list.sessions ?? [];
    setSessions(rows);
    const stored = preferred ?? localStorage.getItem(STORAGE_KEY) ?? "";
    const target = rows.find(row => row.id === stored)?.id || rows[0]?.id;
    if (target) {
      adopt(await requestJson<Session>(`/api/precheck/rule-authoring/sessions/${target}`));
    } else {
      setSession(null);
      setDraft(null);
    }
  }

  async function loadRuleSets() {
    try {
      const data = await requestJson<{ rule_sets?: RuleSetVersion[] }>("/api/precheck/rule-sets");
      setRuleSets(data.rule_sets ?? []);
    } catch { /* list is supplementary */ }
  }

  async function loadDomains() {
    try {
      const data = await requestJson<{ domains?: DomainConfig[] }>("/api/precheck/rule-authoring/domains");
      if (data.domains?.length) setDomains(data.domains);
    } catch { /* activity fallback remains available */ }
  }

  useEffect(() => {
    void (async () => {
      try {
        await Promise.all([loadSessions(), loadRuleSets(), loadDomains()]);
      } catch (err) {
        setError((err as Error).message);
      }
    })();
  }, []);

  useEffect(() => {
    messageEnd.current?.scrollIntoView({ block: "end" });
  }, [session?.messages.length]);

  async function run(label: string, work: () => Promise<Session>): Promise<Session | null> {
    if (busy) return null;
    setBusy(label);
    setError("");
    setNotice("");
    try {
      const value = await work();
      adopt(value);
      const last = value.revisions[value.revisions.length - 1];
      if (value.status === "failed") setError(revisionError(last) || "生成失败，请查看修订记录后重试。");
      const list = await requestJson<{ sessions?: SessionSummary[] }>("/api/precheck/rule-authoring/sessions");
      setSessions(list.sessions ?? []);
      return value;
    } catch (err) {
      setError((err as Error).message);
      return null;
    } finally {
      setBusy("");
    }
  }

  async function createSession() {
    if (!newMessage.trim()) {
      setError("请先用自然语言描述要预审的活动和规则。");
      return;
    }
    const created = await run("创建规则任务", () => requestJson<Session>("/api/precheck/rule-authoring/sessions", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: newMessage.trim() }),
    }));
    if (created) setNewMessage("");
  }

  async function sendMessage() {
    if (!session || !message.trim()) return;
    const content = message.trim();
    setMessage("");
    await run("发送补充说明", () => requestJson<Session>(
      `/api/precheck/rule-authoring/sessions/${session.id}/messages`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message: content }) },
    ));
  }

  async function saveSource() {
    if (!session) return;
    await run("保存需求原文", () => requestJson<Session>(
      `/api/precheck/rule-authoring/sessions/${session.id}/source`,
      { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ source: sourceText }) },
    ));
  }

  async function generateDraft() {
    if (!session) return;
    await run("生成本地草稿", () => requestJson<Session>(
      `/api/precheck/rule-authoring/sessions/${session.id}/draft`, { method: "POST" },
    ));
  }

  function openJson() {
    setJsonText(draft ? pretty(draft) : "");
    setJsonMode(true);
  }

  function applyJson() {
    try {
      const parsed = JSON.parse(jsonText);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        setError("规则草稿必须是 JSON 对象，未应用。");
        return;
      }
      setDraft(parsed as Draft);
      setJsonMode(false);
      setError("");
    } catch {
      setError("JSON 语法错误，未应用到草稿。");
    }
  }

  async function saveRevision() {
    if (!session || !draft || !session.latest_revision) return;
    let current = draft;
    if (jsonMode) {
      try {
        current = JSON.parse(jsonText) as Draft;
      } catch {
        setError("JSON 语法错误，未保存修订。");
        return;
      }
      if (!current || typeof current !== "object" || Array.isArray(current)) {
        setError("规则草稿必须是 JSON 对象，未保存修订。");
        return;
      }
      setDraft(current);
      setJsonMode(false);
    }
    await run("保存人工修订", () => requestJson<Session>(
      `/api/precheck/rule-authoring/sessions/${session.id}/revisions`,
      {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          base_revision: session.latest_revision, draft: current, note: note || null,
        }),
      },
    ));
  }

  async function publish() {
    if (!session || !session.latest_revision || !session.latest_draft_sha || !gate.allowed) return;
    const published = await run("发布规则集", () => requestJson<Session>(
      `/api/precheck/rule-authoring/sessions/${session.id}/publish`,
      {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ revision: session.latest_revision, draft_sha: session.latest_draft_sha }),
      },
    ));
    if (published) {
      setNotice("已发布并冻结；现在可以在「材料预审」中选择这个规则集版本。");
      await loadRuleSets();
    }
  }

  async function activate(ruleSet: RuleSetVersion) {
    if (activating) return;
    setActivating(`${ruleSet.rule_set_id}@@${ruleSet.version}`);
    setError("");
    try {
      await requestJson(`/api/precheck/rule-sets/${ruleSet.rule_set_id}/versions/${encodeURIComponent(ruleSet.version)}/activate`, {
        method: "POST",
      });
      await loadRuleSets();
      setNotice(`已将 ${ruleSet.rule_set_id}@${ruleSet.version} 设为当前版本，材料预审默认选择它。`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setActivating("");
    }
  }

  function patchRule(index: number, patch: Partial<Rule>) {
    if (!draft || !Array.isArray(draft.rules)) return;
    const nextRules = draft.rules.map((rule, i) => (i === index ? { ...rule, ...patch } : rule));
    setDraft({ ...draft, rules: nextRules });
  }

  function patchConstraint(index: number, constraint: Constraint) {
    patchRule(index, { constraint });
  }

  function startNew() {
    setSession(null);
    setDraft(null);
    setError("");
    setNotice("");
    setNewMessage("");
  }

  if (!session) {
    return <section className="rule-authoring" aria-label="规则管理">
      <div className="ra-onboarding">
        <div>
          <p className="ra-eyebrow">规则管理 · 对话生成</p>
          <h2>用自然语言生成材料预审规则集</h2>
          <p className="ra-note">先描述活动、检查字段、必填或选填、格式/长度/范围、例外和暂不支持的要求。AI 只出草稿，你核对业务含义后再确认发布；材料预审只使用已发布的冻结版本。</p>
        </div>
        <label className="ra-domain-pick">
          <span>材料类型</span>
          <Select
            aria-label="材料类型"
            value={newDomain}
            onChange={setNewDomain}
            options={(domains.length ? domains : [ACTIVITY_DOMAIN]).map(row => ({ value: row.key, label: row.label }))}
          />
          <small className="ra-note">当前领域决定规则可用的字段、场景、人群和规则类型。</small>
        </label>
        <Input.TextArea
          rows={7}
          maxLength={8000}
          value={newMessage}
          onChange={event => setNewMessage(event.target.value)}
          aria-label="需求描述"
          placeholder={newDomain === "invoice"
            ? "例如：增值税发票基础预检，要检查发票号码、开票日期、购买方名称、销售方名称、金额、税额、税率、价税合计；发票号码为 8–20 位数字，开票日期为 YYYY-MM-DD，金额/税额/税率在合理范围内，价税合计等于金额与税额之和（容差 0.01）；二维码和图片真伪校验暂不支持。"
            : "例如：校园交流会报名材料预审，要检查申请人姓名、联系人邮箱、手机号；学生必填邮箱，工作人员邮箱选填；姓名 2–30 字，邮箱格式且不超过 100 字，手机号 11 位中国大陆号码；社区志愿活动年龄 16–120 岁；证件照分辨率检查暂不支持。"}
        />
        <div className="ra-actions">
          <Button type="primary" loading={busy === "创建规则任务"} disabled={!!busy || !newMessage.trim()} onClick={() => void createSession()}>开始对话</Button>
          <span className="ra-note">提交后会保存为本次规则集的需求原文，后续补充说明也会追加到原文。</span>
        </div>
        {error && <Alert type="error" showIcon message={error} />}
        {sessions.length > 0 && (
          <div className="ra-recent">
            <h3>历史规则任务</h3>
            <div className="ra-recent-list">{sessions.slice(0, 6).map(row => (
              <button type="button" key={row.id} className="ra-recent-item" onClick={() => void loadSessions(row.id)}>
                <strong>{row.title || "未命名规则集"}</strong>
                <span>{row.rule_set_id}{row.latest_version ? `@${row.latest_version}` : ""} · {STATUS_LABELS[row.status] || row.status}</span>
              </button>
            ))}</div>
          </div>
        )}
      </div>
    </section>;
  }

  const lastPublication = session.latest_publication;
  const domainConfig = session.domain_config || domains.find(row => row.key === session.domain) || ACTIVITY_DOMAIN;
  const busyAny = !!busy;
  return <section className="rule-authoring" aria-label="规则管理">
    <div className="ra-toolbar">
      <div className="ra-toolbar-left">
        <Tag color={statusColor(session.status)}>{STATUS_LABELS[session.status] || session.status}</Tag>
        <Tag>{domainConfig.label}</Tag>
        <span className="ra-board-id">{session.rule_set_id}</span>
        <span className="ra-note">AI 只生成草稿；未人工确认发布前，材料预审不会读取。</span>
      </div>
      <div className="ra-toolbar-right">
        {sessions.length > 0 && (
          <Select
            aria-label="历史规则任务"
            value={session.id}
            style={{ width: 240 }}
            disabled={busyAny}
            onChange={id => { if (id !== session.id) void loadSessions(id); }}
            options={sessions.map(row => ({
              value: row.id,
              label: `${row.title || "未命名规则集"} · ${STATUS_LABELS[row.status] || row.status}${row.latest_version ? ` · @${row.latest_version}` : ""}`,
            }))}
          />
        )}
        <Button disabled={busyAny} onClick={startNew}>新建规则集</Button>
      </div>
    </div>

    {error && <Alert type="warning" showIcon closable message={error} onClose={() => setError("")} />}
    {notice && <Alert type="success" showIcon closable message={notice} onClose={() => setNotice("")} />}
    {session.error === "model_error" && !error && (
      <Alert type="warning" showIcon message="本地模型暂时无法回复，但你的需求已保存；可以稍后继续对话或直接生成草稿。" />
    )}
    {stale && <Alert type="warning" showIcon message="需求原文已更新，当前草稿对应的原文不一致，请重新生成规则草稿后再保存或发布。" />}
    {!latest && session.messages.length > 0 && (
      <Alert type="info" showIcon message="对话中补充完需求后，点击“生成规则草稿”。AI 可能仍会遗漏或误读，必须人工核对。" />
    )}

    <div className="ra-grid">
      <section className="ra-pane" aria-labelledby="ra-chat-title">
        <div className="ra-pane-head">
          <h2 id="ra-chat-title">1. 需求对话</h2>
          <span>{session.messages.length} 条消息</span>
        </div>
        <div className="ra-chat" role="log" aria-live="polite">
          {session.messages.map((row, index) => (
            <div key={`${row.message_id ?? index}-${row.role}`} className={`ra-bubble ra-bubble--${row.role}`}>
              <b>{row.role === "user" ? "你" : "规则助手"}</b>
              <p>{row.content}</p>
            </div>
          ))}
          {busy === "发送补充说明" && <div className="ra-typing"><Spin size="small" /> 规则助手正在回复…</div>}
          <div ref={messageEnd} />
        </div>
        <Input.TextArea
          rows={3}
          maxLength={4000}
          value={message}
          disabled={busyAny}
          onChange={event => setMessage(event.target.value)}
          aria-label="补充说明"
          placeholder="补充适用人群、例外、字段约束或不支持的要求…"
        />
        <div className="ra-actions">
          <Button type="primary" loading={busy === "发送补充说明"} disabled={busyAny || !message.trim()} onClick={() => void sendMessage()}>发送补充</Button>
          <Button loading={busy === "生成本地草稿"} disabled={busyAny || !session.source.trim()} onClick={() => void generateDraft()}>生成规则草稿</Button>
        </div>

        <div className="ra-source">
          <div className="ra-pane-head">
            <h3>需求原文（P 段落）</h3>
            <Button size="small" disabled={busyAny} onClick={() => { if (editingSource) setEditingSource(false); else { setSourceText(session.source); setEditingSource(true); } }}>
              {editingSource ? "取消编辑" : "编辑原文"}
            </Button>
          </div>
          {editingSource ? <>
            <Input.TextArea rows={6} maxLength={8000} disabled={busyAny} value={sourceText}
              onChange={event => setSourceText(event.target.value)} aria-label="需求原文" />
            <div className="ra-actions">
              <Button size="small" type="primary" loading={busy === "保存需求原文"} disabled={busyAny || !sourceText.trim()} onClick={() => void saveSource()}>保存原文</Button>
              <span className="ra-note">修改原文会保留历史草稿，但旧草稿不能直接保存或发布。</span>
            </div>
          </> : <ParagraphPreview source={session.source} />}
        </div>
      </section>

      <section className="ra-pane" aria-labelledby="ra-draft-title">
        <div className="ra-pane-head">
          <h2 id="ra-draft-title">2. 规则草稿</h2>
          <div className="ra-head-actions">
            {draft && <Button size="small" disabled={busyAny} onClick={() => (jsonMode ? applyJson() : openJson())}>{jsonMode ? "应用 JSON" : "编辑 JSON"}</Button>}
          </div>
        </div>
        {!draft && <p className="ra-empty">还没有草稿。先通过对话补充需求，再点击“生成规则草稿”。</p>}
        {draft && <Input className="ra-title-input" value={draft.title || ""} disabled={busyAny}
          onChange={event => setDraft({ ...draft, title: event.target.value })} aria-label="规则集标题" placeholder="规则集标题" />}
        {draft && jsonMode && (
          <Input.TextArea className="ra-json" rows={18} value={jsonText} disabled={busyAny}
            onChange={event => setJsonText(event.target.value)} aria-label="规则集 JSON" />
        )}
        {draft && !jsonMode && <>
          <Table<Rule>
            size="small"
            pagination={false}
            rowKey="id"
            className="ra-table"
            tableLayout="fixed"
            scroll={{ x: 850 }}
            dataSource={rules}
            columns={[
              { title: "编号", dataIndex: "id", width: 52 },
              {
                title: "字段", width: 106,
                render: (_, rule, index) => <Select size="small" variant="borderless" value={rule.field} style={{ width: 96 }}
                  popupMatchSelectWidth={false} aria-label={`${rule.id} 字段`}
                  onChange={value => patchRule(index, { field: value })}
                  options={domainConfig.fields.map(field => ({ value: field, label: domainConfig.field_labels[field] || field }))} />,
              },
              {
                title: "活动", width: 112,
                render: (_, rule, index) => <Select size="small" variant="borderless" value={rule.event} style={{ width: 104 }}
                  popupMatchSelectWidth={false} aria-label={`${rule.id} 活动`}
                  onChange={value => patchRule(index, { event: value })}
                  options={Object.entries(domainConfig.events).map(([value, label]) => ({ value, label }))} />,
              },
              {
                title: "人群", width: 88,
                render: (_, rule, index) => <Select size="small" variant="borderless" value={rule.scope} style={{ width: 80 }}
                  popupMatchSelectWidth={false} aria-label={`${rule.id} 人群`}
                  onChange={value => patchRule(index, { scope: value })}
                  options={Object.entries(domainConfig.scopes).map(([value, label]) => ({ value, label }))} />,
              },
              {
                title: "类型", width: 82,
                render: (_, rule, index) => <Select size="small" variant="borderless" value={rule.kind} style={{ width: 76 }}
                  popupMatchSelectWidth={false} aria-label={`${rule.id} 类型`}
                  onChange={value => patchRule(index, { kind: value, constraint: defaultConstraint(value, rule.field, domainConfig.formats_by_field) })}
                  options={domainConfig.kinds.map(value => ({ value, label: domainConfig.kind_labels[value] || value }))} />,
              },
              {
                title: "约束", width: 160,
                render: (_, rule, index) => {
                  if (rule.kind === "required" || rule.kind === "optional") return <span className="ra-muted">—</span>;
                  if (rule.kind === "format") {
                    const options = (domainConfig.formats_by_field[rule.field] || []).map(value => ({
                      value, label: domainConfig.format_labels[value] || value,
                    }));
                    return <Select size="small" variant="borderless" value={rule.constraint?.format} style={{ width: 146 }}
                      placeholder="无可用格式" aria-label={`${rule.id} 格式`}
                      options={options} onChange={value => patchConstraint(index, { format: value })} />;
                  }
                  if (rule.kind === "formula") {
                    const right = rule.constraint?.right?.join(" + ") || "未设置";
                    return <span className="ra-formula-readonly" title="公式可在 JSON 中修改">
                      {rule.constraint?.left || rule.field} = {right} ±{rule.constraint?.tolerance ?? 0}
                    </span>;
                  }
                  return <div className="ra-constraint-pair">
                    <InputNumber size="small" min={0} value={rule.constraint?.min ?? 0} aria-label={`${rule.id} 最小值`}
                      onChange={value => patchConstraint(index, { min: Number(value ?? 0), max: rule.constraint?.max ?? 0 })} />
                    <span>–</span>
                    <InputNumber size="small" value={rule.constraint?.max ?? 0} aria-label={`${rule.id} 最大值`}
                      onChange={value => patchConstraint(index, { max: Number(value ?? 0) })} />
                  </div>;
                },
              },
              {
                title: "例外", width: 72,
                render: (_, rule, index) => <Select size="small" variant="borderless" value={rule.exception_of || ""} style={{ width: 64 }}
                  popupMatchSelectWidth={false} aria-label={`${rule.id} 例外`}
                  onChange={value => patchRule(index, { exception_of: value || null })}
                  options={[
                    { value: "", label: "无" },
                    ...rules.filter(other => other.id !== rule.id && other.scope === "all" && other.field === rule.field && other.event === rule.event).map(other => ({ value: other.id, label: other.id })),
                  ]} />,
              },
              { title: "依据", width: 86, render: (_, rule) => <span className="ra-evidence">{rule.evidence?.join("、") || "—"}</span> },
            ]}
          />
          {rules.length === 0 && <p className="ra-empty">草稿没有可执行规则，只记录了问题项。</p>}
          <h3 className="ra-sub">待确认问题（{issues.length}）</h3>
          {issues.length === 0 ? <p className="ra-empty">没有问题项。</p> : <ul className="ra-issues">{issues.map(issue => (
            <li key={issue.id} data-kind={issue.kind}>
              <b>{issue.id} · {ISSUE_LABELS[issue.kind] || issue.kind}</b>
              <span>{issue.question}</span>
              <small>{issue.evidence?.join("、") || "—"}{issue.related_rules?.length ? ` · 关联 ${issue.related_rules.join("、")}` : ""}</small>
            </li>
          ))}</ul>}
          <h3 className="ra-sub">原文对账（{coverage.length} 段）</h3>
          <ul className="ra-coverage">{coverage.map(row => (
            <li key={row.paragraph_id}>
              <b>{row.paragraph_id}</b>
              <span>{COVERAGE_LABELS[row.kind] || row.kind}{row.target_ids?.length ? ` · ${row.target_ids.join("、")}` : ""}</span>
              {row.reason && <small>{row.reason}</small>}
            </li>
          ))}</ul>
          <div className="ra-actions ra-save-row">
            <Input className="ra-note-input" placeholder="修订说明（可选）" maxLength={500} value={note} disabled={busyAny}
              onChange={event => setNote(event.target.value)} aria-label="修订说明" />
            <Button type="primary" loading={busy === "保存人工修订"} disabled={busyAny || !(dirty || jsonMode) || stale || !session.latest_revision} onClick={() => void saveRevision()}>
              保存为新修订
            </Button>
          </div>
          {latest && !latest.ok && <Alert className="ra-alert" type="warning" showIcon message={revisionError(latest)} />}
          {session.revisions.length > 0 && (
            <details className="ra-history">
              <summary>修订记录（{session.revisions.length}）</summary>
              <ol>{session.revisions.map(row => (
                <li key={row.revision} data-ok={row.ok}>
                  <b>#{row.revision} · {row.kind === "human" ? "人工修订" : "模型生成"}</b>
                  <span>{row.ok ? "结构合格" : `结构未通过：${ERRORS[row.extraction?.error || ""] || row.extraction?.error || "未知错误"}`}</span>
                  <small>{row.draft?.version ? `v${row.draft.version}` : ""}{row.note ? ` · ${row.note}` : ""}{row.extraction?.elapsed_ms ? ` · ${(row.extraction.elapsed_ms / 1000).toFixed(1)}s` : ""}</small>
                </li>
              ))}</ol>
            </details>
          )}
        </>}
      </section>

      <aside className="ra-pane ra-side" aria-labelledby="ra-publish-title">
        <h2 id="ra-publish-title">3. 确认与发布</h2>
        <Descriptions size="small" column={2} className="ra-state" items={[
          { key: "revision", label: "最新修订", children: session.latest_revision ?? "—" },
          { key: "version", label: "下一版本", children: session.next_version },
          { key: "valid", label: "结构校验", children: latest ? (latest.ok ? <Tag color="green">通过</Tag> : <Tag color="red">未通过</Tag>) : "—" },
          { key: "sha", label: "草稿摘要", children: <span className="ra-sha">{session.latest_draft_sha ? session.latest_draft_sha.slice(0, 12) : "—"}</span> },
        ]} />
        {latest?.extraction?.raw && !latest.ok && (
          <details className="ra-raw"><summary>查看模型原始输出</summary><pre>{latest.extraction.raw}</pre></details>
        )}
        {session.needs_publish && draft && latest?.ok && (
          <div className="ra-confirm">
            <Checkbox checked={checked} disabled={busyAny} onChange={event => setChecked(event.target.checked)}>我已逐条核对规则、问题与原文依据</Checkbox>
            <Button type="primary" loading={busy === "发布规则集"} disabled={busyAny || !gate.allowed} onClick={() => void publish()}>
              确认并发布为 {session.rule_set_id}@{session.next_version}
            </Button>
            <p className="ra-note">{gate.message}</p>
          </div>
        )}
        {session.latest_published && lastPublication && (
          <div className="ra-published">
            <Tag color="green">已冻结发布</Tag>
            <p><strong>{lastPublication.rule_set_id}@{lastPublication.version}</strong></p>
            <p className="ra-note">快照 {lastPublication.snapshot_sha256.slice(0, 16)}…；此版本不可修改，后续修改请保存新修订再发布新版本。</p>
            {onGoReview && <Button type="primary" onClick={onGoReview}>去材料预审选择</Button>}
          </div>
        )}
        {lastPublication && session.status !== "draft" && (
          <p className="ra-note">后续修改会生成新版本；不会覆盖已冻结版本。需要调整当前默认规则版本时，可在下方“已发布规则集”切换。</p>
        )}

        <div className="ra-published-list">
          <h3>已发布规则集（{ruleSets.length}）</h3>
          {ruleSets.length === 0 ? <p className="ra-empty">还没有发布版本。</p> : <ul>{ruleSets.map(row => {
            const key = `${row.rule_set_id}@@${row.version}`;
            return <li key={key}>
              <div>
                <strong>{row.title}</strong>
                <span>{row.rule_set_id}@{row.version}{row.active ? " · 当前版本" : ""}</span>
              </div>
              {row.active ? <Tag color="blue">当前</Tag> : (
                <Button size="small" loading={activating === key} disabled={!!activating || busyAny} onClick={() => void activate(row)}>设为当前</Button>
              )}
            </li>;
          })}</ul>}
        </div>

        <div className="ra-boundary">
          <h3>边界</h3>
          <ul>
            <li>AI 只整理草稿，不执行材料预审，也不自动发布。</li>
            <li>当前字段仅支持：申请人姓名、联系人邮箱、手机号、年龄。</li>
            <li>图片分辨率、OCR、附件检查和跨字段条件只能记录为问题项。</li>
            <li>材料预审只读取已冻结发布的规则集版本。</li>
          </ul>
        </div>
      </aside>
    </div>
  </section>;
}
