import { useEffect, useRef, useState } from "react";
import type { MouseEvent } from "react";
import { Alert, Button, Checkbox, Input, Progress, Select, Steps, Table, Tag, Typography } from "antd";

export function revealRule(event: MouseEvent<HTMLAnchorElement>, target: string) {
  const source = document.getElementById(target);
  if (!source) return;
  event.preventDefault();
  source.focus({ preventScroll: true });
  source.scrollIntoView({ block: "center", inline: "nearest" });
}

const STEPS = [["extract", "提取材料"], ["lookup", "查规则"], ["validate", "校验"], ["draft", "生成草稿"]] as const;
const LABELS: Record<string, string> = { pending: "未执行", running: "执行中", succeeded: "成功", failed: "失败", draft_ready: "草稿已生成，待人工核对", completed: "已确认 · 完成" };
const EVENTS: Record<string, string> = { campus: "校园交流会", community: "社区志愿活动", lecture: "公开讲座" };
const ERRORS: Record<string, string> = { timeout: "超时", interrupted: "执行中断", step_failed: "步骤执行失败" };
const STORAGE_KEY = "local-agent.precheck-workflow.v1";
type Step = { status: string; attempts: number; error?: string };
type Evidence = { id: string; start_line: number; end_line: number; text: string };
type Run = {
  id: string; status: string; steps: Record<string, Step>;
  input: { material: string; event: string; applicant: string };
  draft: null | { draft_id: string; missing_evidence: string[]; evidence: Evidence[]; items: { field: string; status: string; rule_ids: string[] }[] };
  confirmation?: { draft_id: string; confirmed_at: string };
};
type Item = { field: string; status: string; rule_ids: string[] };

const stepStatus = (status?: string): "wait" | "process" | "finish" | "error" => {
  if (status === "succeeded") return "finish";
  if (status === "failed") return "error";
  if (status === "running") return "process";
  return "wait";
};

export default function PrecheckWorkflow({ onViewRules, maxMaterialChars = 48000 }: { onViewRules: () => void; maxMaterialChars?: number }) {
  const [material, setMaterial] = useState("申请人：小林\n联系人邮箱：");
  const [event, setEvent] = useState("community");
  const [applicant, setApplicant] = useState("student");
  const [simulate, setSimulate] = useState(false);
  const [run, setRun] = useState<Run | null>(null);
  const [key, setKey] = useState(() => localStorage.getItem(STORAGE_KEY) || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reviewedDraft, setReviewedDraft] = useState("");
  const [selectedRule, setSelectedRule] = useState<{ draft: string; id: string } | null>(null);
  const reads = useRef(0);
  const submitting = useRef(false);

  async function api(path: string, data?: object) {
    const res = await fetch(`/api/precheck/workflows${path}`, data === undefined ? undefined : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
    });
    if (!res.ok) {
      const body = await res.json().catch(() => null);
      throw new Error(res.status === 404 ? "找不到这次任务，可新建一轮实验。" :
        typeof body?.detail === "string" ? body.detail : "工作流请求失败，请检查本地服务。");
    }
    return await res.json() as Run;
  }

  useEffect(() => {
    if (!key) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function read() {
      const seq = ++reads.current;
      try {
        const value = await api(`/${key}`);
        if (active && seq === reads.current) setRun(value);
        if (active && (value.status === "running" || busy)) timer = setTimeout(read, 350);
      } catch (err) {
        if (active && seq === reads.current && !busy) setError((err as Error).message);
      }
    }
    void read();
    return () => { active = false; if (timer) clearTimeout(timer); };
  }, [key, busy]);

  const overLimit = material.length > maxMaterialChars;
  const overBy = material.length - maxMaterialChars;

  async function execute(retry: boolean) {
    if (submitting.current) return;
    if (!retry && !material.trim()) return;
    if (!retry && overLimit) {
      setError(`材料正文超过上限：当前 ${material.length} 字，最多 ${maxMaterialChars} 字，请删减 ${overBy} 字后再运行。`);
      return;
    }
    submitting.current = true;
    setBusy(true);
    setError("");
    try {
      let id = key;
      if (!retry) {
        const created = await api("", { material, event, applicant, simulate_lookup_timeout: simulate });
        id = created.id;
        localStorage.setItem(STORAGE_KEY, id);
        setKey(id);
        setRun(created);
      }
      const value = await api(`/${id}/run`, {});
      reads.current += 1;
      setRun(value);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  async function confirm() {
    if (submitting.current || run?.status !== "draft_ready" || !run.draft ||
      run.draft.missing_evidence.length || reviewedDraft !== run.draft.draft_id) return;
    submitting.current = true;
    setBusy(true);
    setError("");
    try {
      const value = await api(`/${run.id}/confirm`, { draft_id: run.draft.draft_id });
      reads.current += 1;
      setRun(value);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  const executing = busy || run?.status === "running";
  const activeRule = selectedRule?.draft === run?.draft?.draft_id ? selectedRule?.id : undefined;
  const doneCount = STEPS.filter(([name]) => run?.steps[name]?.status === "succeeded").length;

  return <section aria-label="材料预审工作流">
    <div className="precheck-workspace">
      <form aria-labelledby="precheck-input-title" onSubmit={(e) => { e.preventDefault(); void execute(false); }}>
        <div className="precheck-section-heading">
          <h2 id="precheck-input-title">申请材料</h2>
          <Button type="link" size="small" className="precheck-rule-link" onClick={onViewRules}>查看完整规则</Button>
        </div>
        <div className="precheck-fields">
          <label>活动
            <Select id="flow-event" value={event} disabled={executing} onChange={setEvent} style={{ width: "100%" }}
              options={[{ value: "community", label: "社区志愿活动" }, { value: "campus", label: "校园交流会" }, { value: "lecture", label: "公开讲座" }]} />
          </label>
          <label>报名人类型
            <Select id="flow-applicant" value={applicant} disabled={executing} onChange={setApplicant} style={{ width: "100%" }}
              options={[{ value: "student", label: "学生" }, { value: "staff", label: "工作人员" }]} />
          </label>
        </div>
        <div className="precheck-field-heading">
          <label htmlFor="flow-material">材料正文</label>
          <span className={overLimit ? "precheck-counter-over" : undefined}>
            {material.length} / {maxMaterialChars}{overLimit ? ` · 超出 ${overBy} 字` : ""}
          </span>
        </div>
        <Input.TextArea id="flow-material" required value={material} disabled={executing}
          status={overLimit ? "error" : undefined} aria-invalid={overLimit}
          autoSize={{ minRows: 4, maxRows: 12 }} onChange={(e) => setMaterial(e.target.value)} />
        {overLimit && (
          <Alert type="error" showIcon message={`材料正文超过上限：当前 ${material.length} 字，最多 ${maxMaterialChars} 字，请删减 ${overBy} 字后再运行。`} />
        )}
        <Checkbox className="precheck-check" checked={simulate} disabled={executing} onChange={(e) => setSimulate(e.target.checked)}>
          模拟首次查规则超时（仅演练）
        </Checkbox>
        <div className="precheck-actions">
          <Button type="primary" htmlType="submit" loading={busy} disabled={executing || !material.trim() || overLimit}>新建并运行工作流</Button>
          {key && (run?.status === "failed" || run?.status === "pending") &&
            <Button disabled={executing} onClick={() => void execute(true)}>从未完成步骤继续</Button>}
        </div>
        {error && <Alert type="warning" showIcon message={error} />}
      </form>

      <section className="precheck-progress" aria-labelledby="precheck-progress-title">
        <div className="precheck-section-heading">
          <h2 id="precheck-progress-title">执行进度</h2>
          <Tag color={run?.status === "completed" ? "green" : run?.status === "failed" ? "red" : run?.status === "running" ? "blue" : "default"}
            className="precheck-status" data-state={run?.status}>
            {run ? LABELS[run.status] || run.status : "尚未运行"}
          </Tag>
        </div>
        <Progress percent={Math.round(100 * doneCount / STEPS.length)} size="small" showInfo={false}
          status={run?.status === "failed" ? "exception" : "normal"} />
        <Steps
          direction="vertical"
          size="small"
          items={STEPS.map(([name, label]) => {
            const step = run?.steps[name];
            return {
              title: <span className="step-title"><b>{label}</b><span className="step-state">
                {LABELS[step?.status ?? "pending"]}{step?.error && ` · ${ERRORS[step.error] || step.error}`}
                <small>{step?.attempts ?? 0} 次</small>
              </span></span>,
              status: stepStatus(step?.status),
              description: undefined,
            };
          })}
        />
        {run && <p className="precheck-task">任务 ID：{run.id}</p>}
      </section>
    </div>

    {run && <>
      {run.draft && <section className="precheck-result precheck-review" aria-label="工作流草稿">
        <header className="precheck-review-title">
          <div>
            <h2>{run.confirmation ? "已确认的草稿" : "草稿核对"}</h2>
            <p>{EVENTS[run.input.event]} · {run.input.applicant === "student" ? "学生" : "工作人员"}</p>
          </div>
        </header>
        <div className="precheck-review-grid">
          <div>
            <h3>检查结果</h3>
            <Table<Item>
              size="small"
              pagination={false}
              rowKey="field"
              dataSource={run.draft.items}
              columns={[
                { title: "检查项", dataIndex: "field" },
                { title: "状态", render: (_, row) => <Tag color={row.status === "齐全" ? "green" : row.status === "无规则" ? "default" : "orange"}>{row.status}</Tag> },
                {
                  title: "依据",
                  render: (_, row) => <div className="precheck-citations">{row.rule_ids.length === 0 ? "—" : row.rule_ids.map(id => (
                    <a key={id} aria-current={activeRule === id ? "location" : undefined} href={`#flow-source-${id}`} onClick={(e) => {
                      setSelectedRule({ draft: run.draft!.draft_id, id });
                      revealRule(e, `flow-source-${id}`);
                    }}>{id}</a>
                  ))}</div>,
                },
              ]}
            />
            <h3 className="precheck-material-title">本次提交的材料</h3>
            <blockquote className="precheck-material">{run.input.material}</blockquote>
          </div>
          <section aria-labelledby="precheck-cited-rules" className="precheck-evidence">
            <div className="precheck-section-heading">
              <h3 id="precheck-cited-rules">本次引用的规则</h3>
              <Button type="link" size="small" className="precheck-rule-link" onClick={onViewRules}>查看完整规则</Button>
            </div>
            {run.draft.evidence.length === 0 && <Typography.Text type="secondary">本次没有可引用的规则。</Typography.Text>}
            {run.draft.evidence.map((row) => (
              <article className="precheck-source" data-selected={activeRule === row.id} key={row.id} id={`flow-source-${row.id}`} tabIndex={-1}>
                <p><strong>{row.id}</strong><span>第 {row.start_line === row.end_line ? row.start_line : `${row.start_line}–${row.end_line}`} 行</span></p>
                <blockquote>{row.text}</blockquote>
              </article>
            ))}
          </section>
        </div>
        <div className="precheck-review-footer">
          {run.draft.missing_evidence.length > 0 && (
            <Alert type="warning" showIcon message={`依据不全：${run.draft.missing_evidence.join("、")}。不下结论，不能确认完成。`} />
          )}
          {run.status === "draft_ready" && run.draft.missing_evidence.length === 0 && (
            <div className="precheck-confirm">
              <Checkbox disabled={executing} checked={reviewedDraft === run.draft.draft_id}
                onChange={(e) => setReviewedDraft(e.target.checked ? run.draft!.draft_id : "")}>
                我已核对材料和规则原文
              </Checkbox>
              <Button type="primary" disabled={executing || reviewedDraft !== run.draft.draft_id} onClick={() => void confirm()}>确认完成</Button>
            </div>
          )}
          {run.confirmation && <p className="precheck-note">确认时间：{new Date(run.confirmation.confirmed_at).toLocaleString()}。仅记录本地核对，不代表报名通过。</p>}
        </div>
      </section>}
    </>}
  </section>;
}
