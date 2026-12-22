import SidebarContent from "../components/SidebarContent";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert, App, Button, Checkbox, Collapse, Dropdown, Input, InputNumber, List, Modal, Popover, Progress,
  Select, Slider, Switch, Tag, Tooltip, Typography,
} from "antd";
import type { MenuProps } from "antd";
import {
  DeleteOutlined, EditOutlined, EllipsisOutlined, ExportOutlined, LoadingOutlined, PaperClipOutlined,
  PlusOutlined, RightOutlined, SettingOutlined, StopOutlined,
} from "@ant-design/icons";
import { deleteChat, getChat, getModels, listChats, listDocuments, memoryApi, renameChat, uploadDocument, uploadDocuments } from "../api/client";
import { streamChat } from "../api/sse";
import { discardRejectedTurn } from "../api/chatRecovery";
import type { Conversation, DocumentMeta, MemoryProject, ModelList, SavedMessage } from "../api/types";
import { useSelectedProject } from "../store/selectedProject";
import MessageBubble from "../components/MessageBubble";

const docStatuses: Record<string, string> = { pending: "待索引", indexing: "索引中", ready: "可检索", error: "索引失败" };
const docTagColor: Record<string, string> = { pending: "gold", indexing: "blue", ready: "green", error: "red" };
const MODES = [
  { value: "chat", label: "自由对话" },
  { value: "knowledge", label: "知识库问答" },
  { value: "agent", label: "Agent 工具" },
];
type Effort = "off" | "low" | "high" | "xhigh";
const EFFORT_OPTIONS: { value: Effort; label: string }[] = [
  { value: "off", label: "关闭" },
  { value: "low", label: "低" },
  { value: "high", label: "高" },
  { value: "xhigh", label: "极高" },
];
const MAX_OUTPUT_OPTIONS = [
  { value: "auto", label: "自动" },
  { value: "2048", label: "2K" },
  { value: "8192", label: "8K" },
  { value: "16384", label: "16K" },
  { value: "32768", label: "32K" },
];
const PRESETS: { value: string; label: string; effort: Effort; maxOutput: number; temperature: number }[] = [
  { value: "express", label: "极速（关闭思考 / 8K / 0.3）", effort: "off", maxOutput: 8192, temperature: 0.3 },
  { value: "balanced", label: "均衡（高思考 / 16K / 0.3）", effort: "high", maxOutput: 16384, temperature: 0.3 },
  { value: "deep", label: "精研（高思考 / 32K / 0.2）", effort: "high", maxOutput: 32768, temperature: 0.2 },
  { value: "code", label: "代码（高思考 / 32K / 0.1）", effort: "high", maxOutput: 32768, temperature: 0.1 },
];

export default function ChatPage() {
  const { modal } = App.useApp();
  const project = useSelectedProject();
  const [projects, setProjects] = useState<MemoryProject[]>([]);
  useEffect(() => {
    let alive = true;
    if (project) void memoryApi("projects").then(r => { if (alive) setProjects(r.projects); }).catch(() => {});
    return () => { alive = false; };
  }, [project]);

  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<SavedMessage[]>([]);
  const [attachedDocs, setAttachedDocs] = useState<DocumentMeta[]>([]);
  const [stagedFiles, setStagedFiles] = useState<File[]>([]);
  const [mergeDocs, setMergeDocs] = useState(true);
  const [docTitle, setDocTitle] = useState("");
  const [uploadingDocs, setUploadingDocs] = useState(false);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [active, setActive] = useState<string | null>(sessionStorage.getItem("local-agent-active"));
  const [models, setModels] = useState<ModelList | null>(null);
  const [model, setModel] = useState("");
  const [mode, setMode] = useState<"chat" | "knowledge" | "agent">("chat");
  const [effort, setEffort] = useState<Effort>("off");
  const [maxOutput, setMaxOutput] = useState<number | null>(null);
  const [preset, setPreset] = useState("custom");
  const [useMemory, setUseMemory] = useState(true);
  const [retrievalTopK, setRetrievalTopK] = useState(4);
  const [topP, setTopP] = useState<number | null>(null);
  const [samplingTopK, setSamplingTopK] = useState<number | null>(null);
  const [repeatPenalty, setRepeatPenalty] = useState<number | null>(null);
  const [seed, setSeed] = useState<number | null>(null);
  const [usage, setUsage] = useState<{ used: number; budget: number; remaining: number; output_reserved: number; included_turns: number; total_turns: number; trimmed: boolean; context_window?: number; last_prompt_tokens?: number | null; last_completion_tokens?: number | null } | null>(null);
  const [renaming, setRenaming] = useState<{ id: string; value: string } | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [modelMenuOpen, setModelMenuOpen] = useState(false);
  const [hoveredModel, setHoveredModel] = useState("");

  const [busy, setBusy] = useState(false);
  const usageKey = useRef("");
  useEffect(() => {
    let cancelled = false;
    const key = `${active ?? ""}|${effort}|${maxOutput ?? ""}|${model}`;
    if (usageKey.current !== key) {
      usageKey.current = key;
      setUsage(null);
    }
    // Do not refetch on every streamed token: the saved history only changes
    // when a turn completes, and resetting usage mid-stream makes the panel flash.
    if (!active || busy) return;
    const timer = window.setTimeout(() => {
      const params = new URLSearchParams({
        reasoning: String(effort !== "off"),
        effort,
        model,
      });
      if (maxOutput !== null) params.set("max_output", String(maxOutput));
      void fetch(`/api/chats/${active}/context?${params}`)
        .then(r => { if (!r.ok) throw new Error(); return r.json(); })
        .then(v => { if (!cancelled) setUsage(v); })
        .catch(() => {});
    }, 150);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [active, effort, maxOutput, messages, model, busy]);

  const [temperature, setTemperature] = useState(0.3);
  const [steps, setSteps] = useState<{ seq: number; kind: string; data: Record<string, unknown> }[]>([]);
  const [error, setError] = useState("");
  const controller = useRef<AbortController | null>(null);
  const pending = useRef(false);
  const end = useRef<HTMLDivElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const docsIndexing = attachedDocs.some(doc => doc.status === "pending" || doc.status === "indexing");

  const refresh = useCallback(async () => {
    const result = await listChats();
    setConversations(result.conversations);
  }, []);
  const refreshModels = useCallback(async () => {
    const result = await getModels();
    setModels(result);
    setModel(previous => result.available.some(m => m.name === previous) ? previous
      : result.available.some(m => m.name === result.llm) ? result.llm
        : result.available[0]?.name ?? "");
  }, []);
  useEffect(() => {
    void Promise.all([refresh(), refreshModels()]).catch(e => setError(String(e.message)));
    const key = sessionStorage.getItem("local-agent-active");
    if (key) void getChat(key).then(result => { setMessages(result.messages); setAttachedDocs(result.conversation.documents ?? []); }).catch(() => setActive(null));
    return () => controller.current?.abort();
  }, [refresh, refreshModels]);
  useEffect(() => { if (active) sessionStorage.setItem("local-agent-active", active); else sessionStorage.removeItem("local-agent-active"); }, [active]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [messages]);
  useEffect(() => {
    if (!docsIndexing) return;
    const timer = setInterval(() => {
      void listDocuments().then(result => {
        const latest = new Map(result.documents.map(doc => [doc.document_id, doc]));
        setAttachedDocs(previous => previous.map(doc => latest.get(doc.document_id) ?? doc));
      }).catch(() => undefined);
    }, 2000);
    return () => clearInterval(timer);
  }, [docsIndexing]);

  const stageFiles = (files: FileList | null) => {
    if (!files) return;
    const list = Array.from(files);
    if (list.length) { setStagedFiles(list); setMergeDocs(list.length > 1); }
  };
  const cancelStaged = () => { setStagedFiles([]); setDocTitle(""); };
  const uploadStaged = async () => {
    if (!stagedFiles.length || uploadingDocs) return;
    setUploadingDocs(true); setError("");
    try {
      let uploaded: DocumentMeta[] = [];
      if (stagedFiles.length > 1 && mergeDocs) {
        uploaded = (await uploadDocuments(stagedFiles, { merge: true, title: docTitle.trim() || undefined })).documents;
      } else {
        for (const file of stagedFiles) uploaded.push(await uploadDocument(file));
      }
      setAttachedDocs(previous => {
        const known = new Set(previous.map(doc => doc.document_id));
        return [...previous, ...uploaded.filter(doc => !known.has(doc.document_id))];
      });
      setStagedFiles([]); setDocTitle("");
      if (mode !== "knowledge") setMode("knowledge");
    } catch (e) {
      setError(e instanceof Error ? e.message : "资料上传失败");
    } finally {
      setUploadingDocs(false);
    }
  };
  const removeAttachment = (id: string) => {
    setAttachedDocs(previous => previous.filter(doc => doc.document_id !== id));
  };

  const open = async (id: string) => {
    if (pending.current) return;
    pending.current = true;
    setBusy(true); setError("");
    try {
      const result = await getChat(id);
      setActive(id); setMessages(result.messages); setSteps([]); setAttachedDocs(result.conversation.documents ?? []); setStagedFiles([]);
    } catch (e) { setError(e instanceof Error ? e.message : "会话加载失败"); }
    finally { pending.current = false; setBusy(false); }
  };
  const doRemove = async (id: string) => {
    try {
      await deleteChat(id);
      if (id === active) { setActive(null); setMessages([]); setAttachedDocs([]); setStagedFiles([]); }
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : "删除失败"); }
  };
  const remove = (id: string) => {
    if (busy) return;
    modal.confirm({
      title: "删除这个会话和本地历史？",
      okText: "删除", okButtonProps: { danger: true }, cancelText: "取消",
      onOk: () => doRemove(id),
    });
  };
  const submitRename = () => {
    const id = renaming?.id;
    const title = renaming?.value.trim();
    setRenaming(null);
    if (id && title) void renameChat(id, title).then(refresh).catch(e => setError(e.message));
  };
  const conversationMenu = (id: string): MenuProps => ({
    items: [
      { key: "rename", icon: <EditOutlined />, label: "重命名" },
      { type: "divider" },
      { key: "delete", icon: <DeleteOutlined />, label: "删除", danger: true },
    ],
    onClick: ({ key, domEvent }) => {
      domEvent.stopPropagation();
      if (key === "rename") setRenaming({ id, value: conversations.find(c => c.conversation_id === id)?.title ?? "" });
      if (key === "delete") remove(id);
    },
  });

  const send = async () => {
    const text = input.trim();
    if (!text || pending.current || !model) return;
    if (stagedFiles.length) { setError("先上传或取消待上传的资料"); return; }
    if (mode === "knowledge" && docsIndexing) { setError("资料还在索引，完成后才能基于它提问。"); return; }
    pending.current = true;
    const abort = new AbortController();
    controller.current = abort;
    let key = active;
    let accepted = false;
    const userId = -Date.now();
    const assistantId = userId - 1;
    setInput(""); setError(""); setBusy(true); setSteps([]);
    setMessages(previous => [...previous,
      { id: userId, role: "user", content: text, status: "complete" },
      { id: assistantId, role: "assistant", content: "", thinking: "", status: "generating", model }]);
    const update = (fn: (message: SavedMessage) => SavedMessage) =>
      setMessages(previous => previous.map(m => m.id === assistantId ? fn(m) : m));
    try {
      const effectiveEffort: Effort = mode === "agent" ? "off" : effort;
      await streamChat({
        message: text, model, conversation_id: key,
        ...(!key && project ? { project_id: project } : {}),
        use_knowledge_base: mode === "knowledge", mode, temperature,
        reasoning: effectiveEffort !== "off",
        reasoning_effort: effectiveEffort,
        ...(maxOutput !== null ? { max_output_tokens: maxOutput } : {}),
        use_memory: useMemory,
        top_k: retrievalTopK,
        ...(topP !== null ? { top_p: topP } : {}),
        ...(samplingTopK !== null ? { sampling_top_k: samplingTopK } : {}),
        ...(repeatPenalty !== null ? { repeat_penalty: repeatPenalty } : {}),
        ...(seed !== null ? { seed } : {}),
        document_ids: attachedDocs.map(doc => doc.document_id),
      }, event => {
        if (event.type === "meta" && event.conversation_id) {
          accepted = true;
          key = event.conversation_id; setActive(key);
          if (event.run_id) update(m => ({ ...m, run_id: event.run_id }));
        } else if (event.type === "step" && event.event) {
          const step = event.event;
          setSteps(previous => [...previous, step]);
        } else if (event.type === "thinking") {
          update(m => ({ ...m, thinking: (m.thinking ?? "") + (event.content ?? "") }));
        } else if (event.type === "token") {
          update(m => ({ ...m, content: m.content + (event.content ?? "") }));
        } else if (event.type === "citation") {
          update(m => ({ ...m, citations: event.citations ?? [] }));
        } else if (event.type === "done") {
          update(m => ({
            ...m, status: "complete",
            prompt_tokens: event.prompt_tokens ?? m.prompt_tokens ?? null,
            completion_tokens: event.completion_tokens ?? m.completion_tokens ?? null,
          }));
        } else if (event.type === "error") {
          update(m => ({ ...m, status: "error", error: event.error ?? "生成失败" }));
        }
      }, abort.signal);
    } catch (e) {
      if (abort.signal.aborted) update(m => ({ ...m, status: "interrupted" }));
      else {
        const detail = e instanceof Error ? e.message : "请求失败";
        setError(detail); update(m => ({ ...m, status: "error", error: detail }));
        if (!accepted) {
          setInput(text);
          setMessages(previous => discardRejectedTurn(previous, userId, assistantId));
        }
      }
    } finally {
      // Keep local partial output when cancellation happens before the server
      // has finished recording it. Opening the conversation later reloads it.
      if (accepted && key && !abort.signal.aborted) {
        try { setMessages((await getChat(key)).messages); }
        catch { setError("无法刷新历史，本次回答仍显示在页面中。"); }
      }
      try { await refresh(); } catch { /* Existing chat remains usable. */ }
      controller.current = null; pending.current = false; setBusy(false);
    }
  };

  const exportMarkdown = () => {
    const content = messages.map(m => `## ${m.role === "user" ? "用户" : "助手"}\n\n${m.content}`).join("\n\n");
    const url = URL.createObjectURL(new Blob([content], { type: "text/markdown;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url; a.download = "local-agent-chat.md"; a.click(); URL.revokeObjectURL(url);
  };

  const activeTitle = conversations.find(c => c.conversation_id === active)?.title || "新对话";
  const currentEffort: Effort = mode === "agent" ? "off" : effort;
  const effortLabel = EFFORT_OPTIONS.find(item => item.value === currentEffort)?.label ?? currentEffort;
  const maxOutputValue = maxOutput === null ? "auto" : String(maxOutput);
  const maxOutputLabel = MAX_OUTPUT_OPTIONS.find(item => item.value === maxOutputValue)?.label ?? maxOutputValue;
  const detailModel = models?.available.some(item => item.name === hoveredModel) ? hoveredModel : model;
  const modelPicker = (
    <div className="model-picker">
      <div className="model-picker-list">
        {(models?.available ?? []).map(item => (
          <button key={item.name} type="button"
            className={`model-picker-item${item.name === model ? " selected" : ""}`}
            onMouseEnter={() => setHoveredModel(item.name)}
            onClick={() => setModel(item.name)}>
            <span className="model-picker-check">{item.name === model ? "✓" : ""}</span>
            <span className="model-picker-name">{item.name}</span>
          </button>
        ))}
      </div>
      <div className="model-picker-detail">
        <div className="model-picker-detail-title">{detailModel || "选择模型"}</div>
        <div className="model-picker-meta">当前选择：{model || "—"}{modelMenuOpen && detailModel && detailModel !== model ? "（悬停预览，点击左侧切换）" : ""}</div>
        <div className="model-picker-section">
          <div className="model-picker-row">
            <span>思考强度</span><span className="model-picker-value">{effortLabel}</span>
          </div>
          <div className="model-picker-options">
            {EFFORT_OPTIONS.map(option => (
              <button key={option.value} type="button"
                className={`model-picker-option${currentEffort === option.value ? " active" : ""}`}
                disabled={mode === "agent"}
                onClick={() => { setEffort(option.value); setPreset("custom"); }}>
                {option.label}
              </button>
            ))}
          </div>
          {mode === "agent" && <small className="muted">Agent 模式固定关闭思考</small>}
        </div>
        <div className="model-picker-section">
          <div className="model-picker-row">
            <span>输出上限</span><span className="model-picker-value">{maxOutputLabel}</span>
          </div>
          <div className="model-picker-options">
            {MAX_OUTPUT_OPTIONS.map(option => (
              <button key={option.value} type="button"
                className={`model-picker-option${maxOutputValue === option.value ? " active" : ""}`}
                onClick={() => { setMaxOutput(option.value === "auto" ? null : Number(option.value)); setPreset("custom"); }}>
                {option.label}
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
  const windowTokens = usage?.context_window ?? 131072;
  const realPromptTokens = usage?.last_prompt_tokens ?? null;
  const hasRealUsage = realPromptTokens !== null && realPromptTokens > 0;
  const usagePercent = usage
    ? (hasRealUsage
        ? Math.min(100, Math.round(100 * realPromptTokens / windowTokens))
        : Math.min(100, Math.round(100 * usage.used / usage.budget)))
    : 0;

  const settings = (
    <div className="chat-settings">
      <label className="settings-field">
        <span>本地模型</span>
        <div className="settings-line">
          <Select
            aria-label="本地模型"
            value={model || undefined}
            placeholder="暂无可用模型"
            disabled={busy}
            onChange={setModel}
            style={{ flex: 1 }}
            options={models?.available.map(m => ({ value: m.name, label: m.name })) ?? []}
          />
          <Button size="small" onClick={() => void refreshModels().catch(e => setError(e.message))}>刷新</Button>
        </div>
      </label>
      <label className="settings-field">
        <span>工作模式</span>
        <Select aria-label="工作模式" value={mode} disabled={busy} onChange={v => setMode(v)} style={{ width: "100%" }} options={MODES} />
        <small className="muted">仅本地运行 · 只读工具</small>
      </label>
      <label className="settings-field">
        <span>预设场景</span>
        <Select aria-label="预设场景" value={preset} disabled={busy}
          onChange={v => {
            setPreset(v);
            const chosen = PRESETS.find(item => item.value === v);
            if (chosen) {
              setEffort(chosen.effort);
              setMaxOutput(chosen.maxOutput);
              setTemperature(chosen.temperature);
            }
          }}
          style={{ width: "100%" }}
          options={[{ value: "custom", label: "自定义" }, ...PRESETS.map(item => ({ value: item.value, label: item.label }))]} />
      </label>
      <label className="settings-field">
        <span>创造性 {temperature}</span>
        <Slider aria-label="创造性" min={0} max={1} step={0.1} value={temperature} disabled={busy || mode === "agent"}
          onChange={v => { setTemperature(v); setPreset("custom"); }} tooltip={{ open: undefined }} />
      </label>
      <Collapse
        size="small" ghost className="settings-advanced"
        items={[{
          key: "advanced", label: "高级参数",
          children: <div className="settings-advanced-body">
            <div className="settings-row-switch">
              <span>参考项目记忆</span>
              <Switch size="small" checked={useMemory} disabled={busy || mode === "agent"} onChange={setUseMemory} />
            </div>
            <label className="settings-field">
              <span>知识库检索条数</span>
              <Select aria-label="知识库检索条数" size="small" value={retrievalTopK} disabled={busy || mode !== "knowledge"}
                onChange={setRetrievalTopK} style={{ width: 80 }}
                options={[1, 2, 3, 4, 5, 6].map(n => ({ value: n, label: String(n) }))} />
              {mode !== "knowledge" && <small className="muted">知识库问答模式生效</small>}
            </label>
            <div className="settings-grid">
              <label className="settings-field">
                <span>top_p</span>
                <InputNumber size="small" min={0} max={1} step={0.05} placeholder="0.95" value={topP ?? undefined}
                  disabled={busy} onChange={v => setTopP(typeof v === "number" ? v : null)} style={{ width: "100%" }} />
              </label>
              <label className="settings-field">
                <span>采样 top_k</span>
                <InputNumber size="small" min={1} max={500} step={1} placeholder="20" value={samplingTopK ?? undefined}
                  disabled={busy} onChange={v => setSamplingTopK(typeof v === "number" ? v : null)} style={{ width: "100%" }} />
              </label>
              <label className="settings-field">
                <span>重复惩罚</span>
                <InputNumber size="small" min={0.5} max={2} step={0.05} placeholder="1.0" value={repeatPenalty ?? undefined}
                  disabled={busy} onChange={v => setRepeatPenalty(typeof v === "number" ? v : null)} style={{ width: "100%" }} />
              </label>
              <label className="settings-field">
                <span>随机种子</span>
                <InputNumber size="small" min={0} step={1} precision={0} placeholder="随机" value={seed ?? undefined}
                  disabled={busy} onChange={v => setSeed(typeof v === "number" ? v : null)} style={{ width: "100%" }} />
              </label>
            </div>
          </div>,
        }]}
      />
      <div className="settings-actions">
        <Button size="small" disabled={!active || busy} onClick={() => setRenaming({ id: active!, value: activeTitle })}>重命名会话</Button>
        <Button size="small" icon={<ExportOutlined />} disabled={!messages.length || busy} onClick={exportMarkdown}>导出 Markdown</Button>
      </div>
    </div>
  );

  return <div className="workbench">
    <SidebarContent><aside className="history">
      <span className="list-label">最近</span>
      {!conversations.length && <p className="muted history-empty">还没有会话</p>}
      {conversations.map(chat => (
        <div className={`history-item${active === chat.conversation_id ? " selected" : ""}`} key={chat.conversation_id}>
          <button className="history-open" disabled={busy} onClick={() => void open(chat.conversation_id)} title={chat.title}>{chat.title}</button>
          <Dropdown menu={conversationMenu(chat.conversation_id)} trigger={["click"]} placement="bottomRight">
            <Button className="conversation-more" type="text" size="small" aria-label="会话操作" disabled={busy} icon={<EllipsisOutlined />} />
          </Dropdown>
        </div>
      ))}
    </aside></SidebarContent>

    <section className="chat">
      <header className="work-header">
        <Tooltip title="新开对话">
          <Button type="text" aria-label="新开对话" disabled={busy} icon={<PlusOutlined />}
            onClick={() => { setActive(null); setMessages([]); setAttachedDocs([]); setStagedFiles([]); setDocTitle(""); setError(""); }} />
        </Tooltip>
        <div>
          <strong>{activeTitle}</strong>
          <small>{!active && `项目：${project ? projects.find(p => p.project_id === project)?.name || project : "无项目"} · `}AI 生成可能有误，请核实</small>
        </div>
        <Popover
          open={settingsOpen}
          onOpenChange={setSettingsOpen}
          trigger="click"
          placement="bottomRight"
          content={settings}
          arrow={false}
        >
          <Button type="text" aria-label="对话设置" icon={<SettingOutlined />} />
        </Popover>
      </header>

      {models?.status === "unavailable" && <Alert type="error" showIcon message={models.error} style={{ margin: "8px 22px 0" }} />}
      {error && <Alert type="error" showIcon closable message={error} onClose={() => setError("")} style={{ margin: "8px 22px 0" }} />}

      <div className="messages" aria-live="polite">
        {!messages.length && (
          <div className="empty">
            <h2>local-agent</h2>
            <p>对话保存在本机。先启动 Ollama 并选择已下载的聊天模型。</p>
            <p>开启知识库问答后，会基于已导入资料生成引用回答。</p>
          </div>
        )}
        {messages.map(message => (
          <div key={message.id} id={`message-${message.id}`} className={`message-anchor ${message.role}`}><MessageBubble message={message} /></div>
        ))}
        <div ref={end} />
      </div>

      {steps.length > 0 && (
        <Collapse
          className="flat-collapse run-steps"
          defaultActiveKey={["steps"]}
          items={[{
            key: "steps",
            label: `执行过程 · ${steps.length} 个事件`,
            children: <div className="run-steps-body">
              {steps.map(step => (
                <div key={step.seq} className="run-event">
                  <strong>{step.seq}. {step.kind}</strong>
                  <pre>{JSON.stringify(step.data, null, 2)}</pre>
                </div>
              ))}
            </div>,
          }]}
        />
      )}

      <div className="composer">
        {stagedFiles.length > 0 && (
          <div className="attach-tray">
            <div className="attach-files">
              <strong>待上传 {stagedFiles.length} 个文件</strong>
              <span>{stagedFiles.slice(0, 3).map(file => file.name).join("、")}{stagedFiles.length > 3 ? " 等" : ""}</span>
            </div>
            {stagedFiles.length > 1 && <Checkbox checked={mergeDocs} disabled={uploadingDocs} onChange={e => setMergeDocs(e.target.checked)}>合并为一本书</Checkbox>}
            {stagedFiles.length > 1 && mergeDocs && (
              <Input aria-label="书名" placeholder="书名（可选）" value={docTitle} maxLength={200} disabled={uploadingDocs}
                onChange={e => setDocTitle(e.target.value)} style={{ width: 180 }} />
            )}
            <div className="attach-actions">
              <Button size="small" type="primary" loading={uploadingDocs} onClick={() => void uploadStaged()}>上传并索引</Button>
              <Button size="small" disabled={uploadingDocs} onClick={cancelStaged}>取消</Button>
            </div>
          </div>
        )}

        {attachedDocs.length > 0 && (
          <div className="attached-docs">
            <span className="attached-label">本次资料</span>
            {attachedDocs.map(doc => (
              <Tag
                key={doc.document_id}
                color={docTagColor[doc.status]}
                closable={!busy}
                onClose={e => { e.preventDefault(); removeAttachment(doc.document_id); }}
                closeIcon={<span aria-label={`移除${doc.title}`}>×</span>}
                title={doc.error || doc.title}
              >
                {doc.title} · {docStatuses[doc.status] || doc.status}{doc.status === "indexing" ? ` ${doc.indexed_chunks}/${doc.chunk_count}` : ""}
              </Tag>
            ))}
          </div>
        )}

        <div className="composer-box">
          <Input.TextArea
            aria-label="消息"
            variant="borderless"
            value={input}
            disabled={busy}
            onChange={e => setInput(e.target.value)}
            onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(); } }}
            placeholder="发消息… / 切换工作模式"
            autoSize={{ minRows: 2, maxRows: 8 }}
          />
          <div className="composer-bar">
            <input ref={fileInput} className="visually-hidden" type="file" multiple accept=".md,.markdown,.txt"
              disabled={busy || uploadingDocs} onChange={e => { stageFiles(e.target.files); e.target.value = ""; }} />
            <Button size="small" type="text" icon={<PaperClipOutlined />} disabled={busy || uploadingDocs} onClick={() => fileInput.current?.click()}>资料</Button>
            <Tag className="chip-static">本地电脑</Tag>
            <span className="composer-field">
              <span className="composer-field-label">工作模式</span>
              <Select aria-label="输入区工作模式" size="small" value={mode} onChange={v => setMode(v)} style={{ width: 128 }} options={MODES} />
            </span>
            {docsIndexing && <Tag color="gold" icon={<LoadingOutlined />}>资料索引中</Tag>}
            <span className="muted">按需确认 · 只读工具</span>
            <span className="composer-spacer" />
            <Popover
              open={modelMenuOpen}
              onOpenChange={open => { setModelMenuOpen(open); if (open) setHoveredModel(model); }}
              trigger="click"
              placement="topRight"
              arrow={false}
              content={modelPicker}
            >
              <Button size="small" type="text" className="model-chip" aria-label="选择模型与生成参数">
                <span className="model-chip-name">{model || "暂无模型"}</span>
                <span className="model-chip-meta">{effortLabel} · {maxOutputLabel}</span>
                <RightOutlined />
              </Button>
            </Popover>
            {busy
              ? <Button type="primary" danger icon={<StopOutlined />} onClick={() => controller.current?.abort()}>停止</Button>
              : <Button type="primary" disabled={!input.trim() || !model || uploadingDocs || stagedFiles.length > 0 || (mode === "knowledge" && docsIndexing)} onClick={() => void send()}>发送</Button>}
          </div>
        </div>
      </div>
    </section>

    <aside className="chat-summary">
      <header className="summary-heading">对话摘要</header>
      <div className="summary-block">
        <h3>问题目录</h3>
        {messages.filter(m => m.role === "user").length === 0 && <p className="summary-sub">还没有提问。</p>}
        {messages.filter(m => m.role === "user").map((m, i) => (
          <button className="question-link" key={m.id} title={m.content}
            onClick={() => document.getElementById(`message-${m.id}`)?.scrollIntoView({ behavior: "smooth", block: "start" })}>
            {i + 1}. {m.content}
          </button>
        ))}
      </div>
      <div className="summary-block">
        <h3>上下文用量</h3>
        {usage ? <>
          <Progress percent={usagePercent} showInfo={false} size="small" strokeColor="#5b7cfa" />
          {hasRealUsage ? <>
            <p className="summary-line">本轮输入 {((realPromptTokens ?? 0) / 1024).toFixed(1)}K / {(windowTokens / 1024).toFixed(1)}K · {usagePercent}%</p>
            <p className="summary-sub">真实 token（来自 Ollama），回复 {usage.last_completion_tokens ?? 0} tokens。保守裁剪预算 {(usage.used / 1024).toFixed(1)}K / {(usage.budget / 1024).toFixed(1)}K · 历史 {usage.included_turns}/{usage.total_turns} 轮。</p>
          </> : <>
            <p className="summary-line">{(usage.used / 1024).toFixed(1)}K / {(usage.budget / 1024).toFixed(1)}K · 剩余 {(usage.remaining / 1024).toFixed(1)}K</p>
            <p className="summary-sub">尚无真实 token 记录（发一轮后更新），暂按 UTF-8 字节保守估算。历史 {usage.included_turns}/{usage.total_turns} 轮。</p>
          </>}
          {usage.trimmed && <p className="summary-sub">旧轮次已从模型输入裁剪，完整历史仍可查看。需要旧信息时请重新引用。</p>}
        </> : <p className="summary-sub">{active ? "用量暂不可用" : "新对话尚无历史"}</p>}
      </div>
      <div className="summary-block">
        <h3>当前对话</h3>
        <p className="summary-title">{activeTitle}</p>
        <p className="summary-sub">{messages.length} 条消息 · {MODES.find(m => m.value === mode)?.label}</p>
        <p className="summary-sub">模型 {model || "—"}</p>
        <p className="summary-sub">资料 {attachedDocs.length ? attachedDocs.map(doc => doc.title).join("、") : "未附加（检索全部知识库）"}</p>
      </div>
      <div className="summary-block">
        <h3>最近执行</h3>
        {steps.length === 0
          ? <p className="summary-sub">本对话还没有工具执行记录。</p>
          : <List size="small" dataSource={steps.slice(-6)} renderItem={step => <List.Item className="summary-step"><Typography.Text code>{step.kind}</Typography.Text></List.Item>} />}
      </div>
      <div className="summary-block">
        <h3>对话产物</h3>
        {messages.length > 0
          ? <Button size="small" icon={<ExportOutlined />} disabled={busy} onClick={exportMarkdown}>导出 Markdown</Button>
          : <p className="summary-sub">还没有内容可以导出。</p>}
      </div>
      <div className="summary-block">
        <h3>策略</h3>
        <p className="summary-sub">仅连本机模型与本地索引，不外发数据。Agent 模式下的文件改动需你确认。</p>
      </div>
    </aside>

    <Modal
      open={!!renaming}
      title="重命名会话"
      okText="保存"
      cancelText="取消"
      onCancel={() => setRenaming(null)}
      onOk={submitRename}
      destroyOnClose
    >
      <Input autoFocus value={renaming?.value ?? ""} maxLength={80}
        onChange={e => setRenaming(r => r && { ...r, value: e.target.value })}
        onPressEnter={submitRename} />
    </Modal>
  </div>;
}
