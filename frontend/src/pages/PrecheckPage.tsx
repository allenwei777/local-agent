import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Alert, Button, Collapse, Input, Modal, Segmented, Select, Table, Tag, Typography } from "antd";
import { useLocation, useNavigate } from "react-router-dom";
import PrecheckReviewWorkspace from "./PrecheckReviewWorkspace";
import RuleAuthoringWorkspace from "./RuleAuthoringWorkspace";
import PrecheckWorkflow, { revealRule } from "./PrecheckWorkflow";
import "./precheck.css";

type Item = { field: string; status: string; rule_ids: string[] };
type Evidence = { id: string; start_line: number; end_line: number; text: string };
type Result = {
  draft: Item[];
  tool: { name: string; rules: unknown[] };
  retrieval?: { source: string; evidence: Evidence[]; incomplete_fields: string[] };
};

const DEFAULT_MAX_MATERIAL_CHARS = 48000;

const SAMPLE_RULES = JSON.stringify([
  { id: "R1", field: "申请人姓名", required: true, scope: "all" },
  { id: "R2", field: "联系人邮箱", required: true, scope: "student" },
], null, 2);

function FullRulesDialog({ onClose }: { onClose: () => void }) {
  const [text, setText] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const request = new AbortController();
    async function load() {
      try {
        const response = await fetch("/api/precheck/workflows/rules", { signal: request.signal });
        if (!response.ok || !response.headers.get("content-type")?.startsWith("text/plain")) throw new Error("规则全文不可用");
        const content = await response.text();
        if (!request.signal.aborted) setText(content);
      } catch {
        if (!request.signal.aborted) setFailed(true);
      }
    }
    void load();
    return () => request.abort();
  }, []);

  return (
    <Modal
      open
      title="完整规则"
      onCancel={onClose}
      onOk={onClose}
      okText="关闭"
      cancelButtonProps={{ style: { display: "none" } }}
      width={760}
      styles={{ body: { maxHeight: "70vh", overflow: "auto" } }}
      destroyOnClose
    >
      <Typography.Paragraph type="secondary" style={{ marginTop: 0 }}>
        这里是当前内置规则全文。核对已生成的草稿时，以该任务保存的引用为准。
      </Typography.Paragraph>
      {failed ? <Alert type="error" showIcon message="暂时无法读取规则全文，请关闭后重试。" />
        : text === null ? <Typography.Text type="secondary">正在读取规则全文…</Typography.Text>
          : <pre className="precheck-rules-pre">{text.split(/\r?\n/).map((line, i) => (
            <span className="precheck-rule-line" key={i}>
              <span className="precheck-rule-number" aria-hidden="true">{i + 1}</span><span>{line || " "}</span>
            </span>
          ))}</pre>}
    </Modal>
  );
}

export default function PrecheckPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const isRules = location.pathname.startsWith("/precheck/rules");
  const [showRules, setShowRules] = useState(false);
  const [maxMaterialChars, setMaxMaterialChars] = useState(DEFAULT_MAX_MATERIAL_CHARS);
  const [precheckModel, setPrecheckModel] = useState("");
  const [material, setMaterial] = useState("申请人：小林\n联系人邮箱：");
  const [applicant, setApplicant] = useState("student");
  const [rules, setRules] = useState(SAMPLE_RULES);
  const [eventType, setEventType] = useState("campus");
  const [status, setStatus] = useState("尚未运行");
  const [result, setResult] = useState<Result | null>(null);
  const [pending, setPending] = useState(false);
  const current = useRef<AbortController | null>(null);
  const overLimit = material.length > maxMaterialChars;
  const overBy = material.length - maxMaterialChars;

  useEffect(() => {
    const request = new AbortController();
    void fetch("/api/precheck/reviews/config", { signal: request.signal })
      .then(response => response.ok ? response.json() : null)
      .then(data => {
        if (request.signal.aborted || !data) return;
        if (Number.isFinite(data.max_material_chars)) setMaxMaterialChars(data.max_material_chars);
        if (typeof data.model === "string") setPrecheckModel(data.model);
      })
      .catch(() => {});
    return () => request.abort();
  }, []);

  useEffect(() => () => {
    const request = current.current;
    current.current = null;
    request?.abort();
  }, []);

  function cancel() {
    const request = current.current;
    if (!request) return;
    current.current = null;
    request.abort();
    setPending(false);
    setResult(null);
    setStatus("已取消，未生成草稿。");
  }

  async function submit(event?: FormEvent) {
    event?.preventDefault();
    if (current.current) return;
    setResult(null);
    let parsed: unknown;
    try { parsed = eventType === "manual" ? JSON.parse(rules) : []; } catch { parsed = null; }
    if (!Array.isArray(parsed)) {
      setStatus("规则必须是 JSON 数组，未生成草稿。");
      return;
    }
    if (!material.trim()) {
      setStatus("请填写申请材料，未生成草稿。");
      return;
    }
    if (overLimit) {
      setStatus(`材料正文超过上限：当前 ${material.length} 字，最多 ${maxMaterialChars} 字，请删减 ${overBy} 字后再预审。`);
      return;
    }
    const request = new AbortController();
    current.current = request;
    setPending(true);
    setStatus("正在查询规则并检查材料…");
    try {
      const response = await fetch("/api/precheck", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ material, applicant, rules: parsed, ...(eventType === "manual" ? {} : { event: eventType }) }),
        signal: request.signal,
      });
      const data = await response.json();
      if (current.current !== request) return;
      if (!response.ok) {
        setStatus(typeof data.message === "string" ? data.message : response.status === 422
          ? "输入字段或规则不合法，未生成草稿。" : "预审失败，未生成草稿。");
        return;
      }
      if (!Array.isArray(data?.draft) || data.draft.length !== 2 || !Array.isArray(data.tool?.rules)) {
        throw new Error("Invalid precheck response");
      }
      setResult(data);
      setStatus("预审完成，请核对草稿。");
    } catch {
      if (current.current === request) setStatus("无法取得有效结果，未生成草稿。");
    } finally {
      if (current.current === request) {
        current.current = null;
        setPending(false);
      }
    }
  }

  return (
    <section className="precheck-page">
      <div className="precheck-shell">
        <header className="precheck-header">
          <div>
            <p className="precheck-eyebrow">LOCAL AGENT / 实验工作台</p>
            <h1>材料预审</h1>
            <p className="precheck-note">{isRules
              ? "用自然语言澄清需求并生成规则草稿；确认发布后，材料预审只读取已冻结的规则集版本。"
              : <>检查报名材料，对照规则原文，再由你确认草稿。单份材料正文最多 <strong className="precheck-limit">{maxMaterialChars} 字</strong>。{precheckModel ? ` 当前模型：${precheckModel}` : ""}</>}</p>
          </div>
          <Tag className="precheck-local" color="green">仅本机处理</Tag>
        </header>
        <div className="precheck-subnav">
          <Segmented
            aria-label="材料预审子模块"
            value={isRules ? "rules" : "review"}
            onChange={key => navigate(key === "rules" ? "/precheck/rules" : "/precheck")}
            options={[
              { value: "review", label: "材料预审" },
              { value: "rules", label: "规则管理" },
            ]}
          />
        </div>

        {isRules ? (
          <RuleAuthoringWorkspace onGoReview={() => navigate("/precheck")} />
        ) : (
          <>
            <PrecheckReviewWorkspace />
            {showRules && <FullRulesDialog onClose={() => setShowRules(false)} />}

            <Collapse
              className="precheck-legacy flat-collapse"
              items={[{
                key: "old-workflow",
                label: "旧版材料预审实验（保留研究记录）",
                children: (
                  <PrecheckWorkflow maxMaterialChars={maxMaterialChars} onViewRules={() => setShowRules(true)} />
                ),
              }, {
                key: "legacy",
                label: "规则试跑（不保存）",
                children: (
                  <>
                    <p className="precheck-note">用合成材料临时试跑内置规则，也可以选择「手填规则」。结果不保存，不会修改主工作流的规则。</p>
                <div className="precheck-legacy-form">
                  <div className="precheck-field-heading">
                    <span>申请材料（纯文本）</span>
                    <span className={overLimit ? "precheck-counter-over" : undefined}>
                      {material.length} / {maxMaterialChars}{overLimit ? ` · 超出 ${overBy} 字` : ""}
                    </span>
                  </div>
                  <label aria-label="申请材料（纯文本）">
                    <Input.TextArea value={material} status={overLimit ? "error" : undefined}
                      aria-invalid={overLimit} required disabled={pending} autoSize={{ minRows: 3, maxRows: 8 }}
                      onChange={e => setMaterial(e.target.value)} />
                  </label>
                  {overLimit && (
                    <Alert type="error" showIcon message={`材料正文超过上限：当前 ${material.length} 字，最多 ${maxMaterialChars} 字，请删减 ${overBy} 字后再预审。`} />
                  )}
                  <label>报名人类型
                    <Select value={applicant} disabled={pending} onChange={setApplicant} style={{ width: "100%" }}
                      options={[{ value: "student", label: "学生" }, { value: "staff", label: "工作人员" }]} />
                  </label>
                  <label>规则来源
                    <Select value={eventType} disabled={pending} onChange={setEventType} style={{ width: "100%" }}
                      options={[
                        { value: "campus", label: "规则库 · 校园交流会" },
                        { value: "community", label: "规则库 · 社区志愿活动" },
                        { value: "lecture", label: "规则库 · 公开讲座" },
                        { value: "manual", label: "手填规则" },
                      ]} />
                  </label>
                  {eventType === "manual" && (
                    <label>规则（JSON）
                      <Input.TextArea value={rules} spellCheck={false} disabled={pending} autoSize={{ minRows: 6, maxRows: 16 }}
                        className="mono" onChange={e => setRules(e.target.value)} />
                    </label>
                  )}
                  <div className="precheck-actions">
                    <Button type="primary" disabled={pending || overLimit} onClick={() => void submit()}>开始预审</Button>
                    <Button disabled={!pending} onClick={cancel}>取消</Button>
                  </div>
                </div>

                <section className="precheck-result" aria-label="执行结果">
                  <p role="status" className="precheck-status">{status}</p>
                  {result && <>
                    <h2>待人工核对的草稿</h2>
                    <p className="precheck-note">已查询 {result.tool.rules.length} 条适用规则。</p>
                    <Table<Item>
                      size="small"
                      pagination={false}
                      rowKey="field"
                      dataSource={result.draft}
                      columns={[
                        { title: "检查项", dataIndex: "field" },
                        {
                          title: "状态",
                          render: (_, item) => result.retrieval?.incomplete_fields.includes(item.field)
                            ? <Tag color="orange">依据不全 · 需人工核对</Tag>
                            : <Tag color={item.status === "齐全" ? "green" : "default"}>{item.status}</Tag>,
                        },
                        {
                          title: "依据",
                          render: (_, item) => item.rule_ids.length === 0 ? "—"
                            : result.retrieval
                              ? item.rule_ids.map((id, i) => <span key={id}>
                                  {i > 0 && "、"}<a href={`#precheck-source-${id}`} onClick={e => revealRule(e, `precheck-source-${id}`)}>{id}</a>
                                </span>)
                              : item.rule_ids.join("、"),
                        },
                      ]}
                    />
                    {result.retrieval && (
                      <section aria-label="规则原文">
                        <h2>规则原文</h2>
                        {result.retrieval.evidence.length === 0 && <p>没有召回可引用的规则段落。</p>}
                        {result.retrieval.evidence.map(row => (
                          <article className="precheck-source" key={row.id} id={`precheck-source-${row.id}`} tabIndex={-1}>
                            <p><strong>{row.id}</strong> · {result.retrieval?.source} · 第 {row.start_line === row.end_line ? `${row.start_line} 行` : `${row.start_line}–${row.end_line} 行`}</p>
                            <blockquote>{row.text}</blockquote>
                          </article>
                        ))}
                      </section>
                    )}
                  </>}
                </section>
              </>
            ),
          }]}
        />
          </>
        )}
      </div>
    </section>
  );
}
