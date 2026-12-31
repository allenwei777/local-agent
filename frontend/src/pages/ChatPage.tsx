import SidebarContent from "../components/SidebarContent";
import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  Alert, App, Button, Checkbox, Collapse, Dropdown, Input, InputNumber, List, Modal, Popover, Progress,
  Select, Slider, Switch, Tag, Tooltip, Typography,
} from "antd";
import type { MenuProps } from "antd";
import {
  ArrowUpOutlined, BulbOutlined, CalculatorOutlined, CloseOutlined, CodeOutlined, DeleteOutlined,
  EditOutlined, EllipsisOutlined, ExportOutlined, FileTextOutlined, LoadingOutlined, PictureOutlined,
  PlusOutlined, RightOutlined, SettingOutlined, StopOutlined, ThunderboltOutlined,
} from "@ant-design/icons";
import { deleteChat, getChat, getModels, listChats, listDocuments, memoryApi, renameChat, uploadDocument, uploadDocuments, uploadImage } from "../api/client";
import { providers, type Provider } from "../api/providers";
import { streamChat, streamOnlineChat } from "../api/sse";
import { discardRejectedTurn } from "../api/chatRecovery";
import type { Conversation, DocumentMeta, MemoryProject, ModelList, OnlineTarget, SavedMessage, StreamEvent, UploadedImage } from "../api/types";
import { useSelectedProject } from "../store/selectedProject";
import MessageBubble from "../components/MessageBubble";
import OverflowTooltip from "../components/OverflowTooltip";

const docStatuses: Record<string, string> = { pending: "待索引", indexing: "索引中", ready: "可检索", error: "索引失败" };
const docTagColor: Record<string, string> = { pending: "gold", indexing: "blue", ready: "green", error: "red" };
const MODE_LABELS: Record<string, string> = {
  chat: "自由对话",
  knowledge: "知识库问答",
  agent: "Agent 工具",
};
const CAP_LABELS: Record<string, string> = {
  completion: "对话",
  vision: "识图",
  tools: "工具",
  thinking: "思考",
};
const MAX_CHAT_IMAGES = 6;
const UPLOAD_ACCEPT = [
  ".md", ".markdown", ".txt", ".json", ".jsonl", ".csv", ".tsv", ".yaml", ".yml", ".xml",
  ".html", ".htm", ".log", ".pdf", ".docx", ".pptx", ".xlsx",
  ".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".go", ".rs", ".c", ".cpp", ".h", ".hpp",
  ".cs", ".rb", ".php", ".swift", ".kt", ".sql", ".sh", ".css", ".scss", ".less", ".vue",
  ".svelte", ".toml", ".ini", ".conf", ".properties",
  "image/png", "image/jpeg", "image/webp",
].join(",");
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
type HomeScenario = {
  key: string;
  label: string;
  icon: ReactNode;
  effort: Effort;
  maxOutput: number;
  temperature: number;
  preset: string;
  prompt: string;
  requiresVision?: boolean;
};
const HOME_SCENARIOS: HomeScenario[] = [
  { key: "quick", label: "快速问答", icon: <ThunderboltOutlined />, effort: "off", maxOutput: 8192, temperature: 0.3, preset: "express",
    prompt: "你好，请用三句话介绍你能帮我做什么。" },
  { key: "doc", label: "文档问答", icon: <FileTextOutlined />, effort: "high", maxOutput: 16384, temperature: 0.2, preset: "custom",
    prompt: "请总结这份文档的核心要点，并列出关键结论。" },
  { key: "vision", label: "识图问答", icon: <PictureOutlined />, effort: "high", maxOutput: 16384, temperature: 0.2, preset: "custom",
    prompt: "请描述这张图片的内容，并指出其中的关键信息。", requiresVision: true },
  { key: "code", label: "代码助手", icon: <CodeOutlined />, effort: "high", maxOutput: 32768, temperature: 0.1, preset: "code",
    prompt: "请审查下面这段代码的问题并给出改进建议：\n" },
  { key: "deep", label: "深度分析", icon: <BulbOutlined />, effort: "high", maxOutput: 32768, temperature: 0.2, preset: "deep",
    prompt: "请对下面的问题做深入分析，先列出关键假设，再给出结论：\n" },
  { key: "calc", label: "计算工具", icon: <CalculatorOutlined />, effort: "off", maxOutput: 8192, temperature: 0.1, preset: "custom",
    prompt: "帮我计算 128*256 等于多少，并说明计算过程。" },
];
const HOME_SUGGESTIONS = [
  "帮我写一封委婉的催办邮件",
  "总结我上传文档的核心要点",
  "帮我算一下 128*256 的结果",
  "用通俗的话解释什么是 RAG",
];
const CHAT_SETTINGS_KEY = "local-agent-chat-settings-v1";
type StoredChatSettings = {
  model?: string;
  effort?: Effort;
  maxOutput?: number | null;
  preset?: string;
  temperature?: number;
  useMemory?: boolean;
  retrievalTopK?: number;
  topP?: number | null;
  samplingTopK?: number | null;
  repeatPenalty?: number | null;
  seed?: number | null;
};
function loadChatSettings(): StoredChatSettings {
  if (typeof window === "undefined") return {};
  try {
    const raw = JSON.parse(window.localStorage.getItem(CHAT_SETTINGS_KEY) || "{}") as Record<string, unknown>;
    const result: StoredChatSettings = {};
    if (typeof raw.model === "string" && raw.model) result.model = raw.model;
    if (raw.effort === "off" || raw.effort === "low" || raw.effort === "high" || raw.effort === "xhigh") result.effort = raw.effort;
    if (raw.maxOutput === null || (typeof raw.maxOutput === "number" && Number.isFinite(raw.maxOutput))) result.maxOutput = raw.maxOutput as number | null;
    if (typeof raw.preset === "string") result.preset = raw.preset;
    if (typeof raw.temperature === "number" && Number.isFinite(raw.temperature)) result.temperature = raw.temperature;
    if (typeof raw.useMemory === "boolean") result.useMemory = raw.useMemory;
    if (typeof raw.retrievalTopK === "number" && Number.isInteger(raw.retrievalTopK) && raw.retrievalTopK >= 1 && raw.retrievalTopK <= 6) result.retrievalTopK = raw.retrievalTopK;
    if (raw.topP === null || (typeof raw.topP === "number" && Number.isFinite(raw.topP))) result.topP = raw.topP as number | null;
    if (raw.samplingTopK === null || (typeof raw.samplingTopK === "number" && Number.isFinite(raw.samplingTopK))) result.samplingTopK = raw.samplingTopK as number | null;
    if (raw.repeatPenalty === null || (typeof raw.repeatPenalty === "number" && Number.isFinite(raw.repeatPenalty))) result.repeatPenalty = raw.repeatPenalty as number | null;
    if (raw.seed === null || (typeof raw.seed === "number" && Number.isFinite(raw.seed))) result.seed = raw.seed as number | null;
    return result;
  } catch {
    return {};
  }
}

type ChatDraft = {
  text: string;
  documents: DocumentMeta[];
  files: File[];
  images: UploadedImage[];
  title: string;
};

// Retain drafts while navigating in this tab. A reload clears them.
const drafts = new Map<string, ChatDraft>();

function draftScope(conversation: string | null, target: OnlineTarget | null) {
  if (conversation) return "conversation:" + conversation;
  if (target) return "online:" + JSON.stringify([target.provider_id, target.revision]);
  return "local:new";
}

function onlineConsent(target: OnlineTarget, baseUrl: string) {
  return JSON.stringify([target.provider_id, target.revision, baseUrl]);
}

export default function ChatPage() {
  const { modal } = App.useApp();
  const project = useSelectedProject();
  const [projects, setProjects] = useState<MemoryProject[]>([]);
  useEffect(() => {
    let alive = true;
    if (project) void memoryApi("projects").then(r => { if (alive) setProjects(r.projects); }).catch(() => {});
    return () => { alive = false; };
  }, [project]);

  const [input, setInput] = useState(() =>
    sessionStorage.getItem("local-agent-active") ? "" : drafts.get(draftScope(null, null))?.text ?? "");
  const [messages, setMessages] = useState<SavedMessage[]>([]);
  const [attachedDocs, setAttachedDocs] = useState<DocumentMeta[]>([]);
  const [stagedFiles, setStagedFiles] = useState<File[]>([]);
  const [mergeDocs, setMergeDocs] = useState(true);
  const [docTitle, setDocTitle] = useState("");
  const [uploadingDocs, setUploadingDocs] = useState(false);
  const [attachedImages, setAttachedImages] = useState<UploadedImage[]>([]);
  const [uploadingImage, setUploadingImage] = useState(false);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [active, setActive] = useState<string | null>(sessionStorage.getItem("local-agent-active"));
  const [initialSettings] = useState<StoredChatSettings>(() => loadChatSettings());
  const [models, setModels] = useState<ModelList | null>(null);
  const [model, setModel] = useState(initialSettings.model ?? "");
  const [onlineTarget, setOnlineTarget] = useState<OnlineTarget | null>(null);
  const [onlineProviders, setOnlineProviders] = useState<Provider[]>([]);
  const [confirmOnline, setConfirmOnline] = useState<{ retry?: string } | null>(null);
  const [confirmHistory, setConfirmHistory] = useState(false);
  const [historyOverride, setHistoryOverride] = useState<{ scope: string; allowed: boolean }>();
  const onlineProvider = onlineProviders.find(p => p.provider_id === onlineTarget?.provider_id);
  const onlineProfile = onlineProvider?.revision === onlineTarget?.revision && onlineProvider?.status === "configured"
    ? onlineProvider.profile : undefined;
  const displayedModel = onlineTarget?.model ?? model;
  const onlineDestination = onlineTarget && onlineProfile && onlineConsent(onlineTarget, onlineProfile.base_url);
  const historyStorageKey = active ? "local-agent-online-history:" + active : null;
  const historyScope = historyStorageKey && onlineDestination ? JSON.stringify([historyStorageKey, onlineDestination]) : null;
  const includeHistory = !!(historyScope && (
    historyOverride?.scope === historyScope ? historyOverride.allowed :
      historyStorageKey && sessionStorage.getItem(historyStorageKey) === onlineDestination
  ));
  const setHistoryPermission = (allowed: boolean) => {
    if (!historyScope || !historyStorageKey || !onlineDestination) return;
    if (allowed) {
      sessionStorage.setItem(historyStorageKey, onlineDestination);
      sessionStorage.setItem("local-agent-online-consent:" + active, onlineDestination);
    } else {
      sessionStorage.removeItem(historyStorageKey);
    }
    setHistoryOverride({ scope: historyScope, allowed });
    setConfirmHistory(false);
  };


  const [lastMode, setLastMode] = useState<"" | "chat" | "knowledge" | "agent">("");
  const [effort, setEffort] = useState<Effort>(initialSettings.effort ?? "off");
  const [maxOutput, setMaxOutput] = useState<number | null>(initialSettings.maxOutput ?? null);
  const [preset, setPreset] = useState(initialSettings.preset ?? "custom");
  const [useMemory, setUseMemory] = useState(initialSettings.useMemory ?? true);
  const [retrievalTopK, setRetrievalTopK] = useState(initialSettings.retrievalTopK ?? 4);
  const [topP, setTopP] = useState<number | null>(initialSettings.topP ?? null);
  const [samplingTopK, setSamplingTopK] = useState<number | null>(initialSettings.samplingTopK ?? null);
  const [repeatPenalty, setRepeatPenalty] = useState<number | null>(initialSettings.repeatPenalty ?? null);
  const [seed, setSeed] = useState<number | null>(initialSettings.seed ?? null);
  const [usage, setUsage] = useState<{ used: number; budget: number; remaining: number; output_reserved: number; included_turns: number; total_turns: number; trimmed: boolean; context_window?: number; last_prompt_tokens?: number | null; last_completion_tokens?: number | null } | null>(null);
  const [renaming, setRenaming] = useState<{ id: string; value: string } | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [modelMenuOpen, setModelMenuOpen] = useState(false);

  const [busy, setBusy] = useState(false);
  const readyForDraft = useRef(false);
  const scope = draftScope(active, onlineTarget);
  const restoreDraft = useCallback((key: string | null, target: OnlineTarget | null, documents: DocumentMeta[] = []) => {
    const saved = drafts.get(draftScope(key, target));
    setInput(saved?.text ?? "");
    setAttachedDocs(target ? [] : saved?.documents ?? documents);
    setStagedFiles(target ? [] : saved?.files ?? []);
    setAttachedImages(target ? [] : saved?.images ?? []);
    setDocTitle(target ? "" : saved?.title ?? "");
  }, []);
  useEffect(() => {
    if (!readyForDraft.current || busy) return;
    if (input || attachedDocs.length || stagedFiles.length || attachedImages.length || docTitle) {
      drafts.set(scope, {
        text: input, documents: attachedDocs, files: stagedFiles, images: attachedImages, title: docTitle,
      });
    } else {
      drafts.delete(scope);
    }
  }, [scope, busy, input, attachedDocs, stagedFiles, attachedImages, docTitle]);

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
    if (!active || busy || onlineTarget) return;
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
  }, [active, effort, maxOutput, messages, model, busy, onlineTarget]);

  const [temperature, setTemperature] = useState(initialSettings.temperature ?? 0.3);
  useEffect(() => {
    if (!model) return;
    try {
      const data: StoredChatSettings = {
        model, effort, maxOutput, preset, temperature, useMemory, retrievalTopK,
        topP, samplingTopK, repeatPenalty, seed,
      };
      window.localStorage.setItem(CHAT_SETTINGS_KEY, JSON.stringify(data));
    } catch {
      /* localStorage may be unavailable in private or restricted contexts. */
    }
  }, [model, effort, maxOutput, preset, temperature, useMemory, retrievalTopK, topP, samplingTopK, repeatPenalty, seed]);
  const [steps, setSteps] = useState<{ seq: number; kind: string; data: Record<string, unknown> }[]>([]);
  const [error, setError] = useState("");
  const controller = useRef<AbortController | null>(null);
  const pending = useRef(false);
  const end = useRef<HTMLDivElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const docsIndexing = attachedDocs.some(doc => doc.status === "pending" || doc.status === "indexing");
  const currentModelCapabilities = models?.available.find(m => m.name === model)?.capabilities ?? [];
  const supportsVision = !onlineTarget && currentModelCapabilities.includes("vision");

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
  const refreshProviders = useCallback(async () => {
    const result = await providers.list();
    setOnlineProviders(result.external_providers);
  }, []);
  useEffect(() => {
    let live = true;
    void Promise.all([refresh(), refreshModels()]).catch(e => { if (live) setError(String(e.message)); });
    void refreshProviders().catch(() => {});
    const key = sessionStorage.getItem("local-agent-active");
    if (key) {
      pending.current = true;
      setBusy(true);
      void getChat(key).then(result => {
        if (!live) return;
        const target = result.conversation.online_target ?? null;
        setOnlineTarget(target);
        setMessages(result.messages);
        restoreDraft(key, target, result.conversation.documents);
      }).catch(() => {
        if (live) { setActive(null); restoreDraft(null, null); }
      }).finally(() => {
        if (live) { readyForDraft.current = true; pending.current = false; setBusy(false); }
      });
    } else {
      restoreDraft(null, null);
      readyForDraft.current = true;
    }
    return () => { live = false; readyForDraft.current = false; controller.current?.abort(); };
  }, [refresh, refreshModels, refreshProviders, restoreDraft]);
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

  const stageFiles = (files: FileList | File[] | null) => {
    if (!files) return;
    const list = Array.from(files);
    if (list.length) { setStagedFiles(list); setMergeDocs(list.length > 1); }
  };
  const cancelStaged = () => { setStagedFiles([]); setDocTitle(""); };
  const stageImages = async (files: FileList | File[] | null) => {
    const selected = Array.from(files ?? []);
    if (!selected.length) return;
    if (!supportsVision) {
      setError("当前模型不支持图片识别，请切换到标注「识图」的模型（如 qwen4）。");
      return;
    }
    const remaining = MAX_CHAT_IMAGES - attachedImages.length;
    if (remaining <= 0) {
      setError(`每条消息最多附带 ${MAX_CHAT_IMAGES} 张图片。`);
      return;
    }
    setUploadingImage(true); setError("");
    try {
      const uploaded: UploadedImage[] = [];
      for (const file of selected.slice(0, remaining)) {
        uploaded.push(await uploadImage(file));
      }
      setAttachedImages(previous => {
        const known = new Set(previous.map(img => img.image_id));
        return [...previous, ...uploaded.filter(img => !known.has(img.image_id))];
      });
      if (selected.length > remaining) {
        setError(`每条消息最多附带 ${MAX_CHAT_IMAGES} 张图片，已保留前 ${remaining} 张。`);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "图片上传失败");
    } finally {
      setUploadingImage(false);
    }
  };
  const isImageFile = (file: File) => file.type.startsWith("image/") || /\.(png|jpe?g|webp|gif|bmp|heic)$/i.test(file.name);
  const pickFiles = (files: FileList | null) => {
    if (onlineTarget || uploadingDocs || uploadingImage) return;
    const list = Array.from(files ?? []);
    if (!list.length) return;
    const images = list.filter(isImageFile);
    const docs = list.filter(file => !isImageFile(file));
    if (docs.length) stageFiles(docs);
    if (images.length) void stageImages(images);
  };
  const focusInput = () => requestAnimationFrame(() => {
    const element = document.getElementById("chat-input") as HTMLTextAreaElement | null;
    element?.focus();
    element?.setSelectionRange(element.value.length, element.value.length);
  });
  const applyScenario = (scenario: HomeScenario) => {
    if (busy) return;
    if (scenario.requiresVision && !supportsVision) {
      setError("当前模型不支持图片识别，请切换到标注「识图」的模型（如 qwen4）。");
      return;
    }
    setPreset(scenario.preset);
    setEffort(scenario.effort);
    setMaxOutput(scenario.maxOutput);
    setTemperature(scenario.temperature);
    setInput(scenario.prompt);
    focusInput();
    if (scenario.requiresVision) window.setTimeout(() => fileInput.current?.click(), 60);
  };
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
    if (pending.current || uploadingDocs || uploadingImage || id === active) return;
    pending.current = true;
    setBusy(true); setError("");
    try {
      const result = await getChat(id);
      const target = result.conversation.online_target ?? null;
      setOnlineTarget(target);
      setActive(id);
      setMessages(result.messages);
      setSteps([]);
      setLastMode("");
      restoreDraft(id, target, result.conversation.documents);
    } catch (e) { setError(e instanceof Error ? e.message : "会话加载失败"); }
    finally { pending.current = false; setBusy(false); }
  };
  const doRemove = async (id: string) => {
    try {
      await deleteChat(id);
      drafts.delete(draftScope(id, null));
      sessionStorage.removeItem("local-agent-online-consent:" + id);
      sessionStorage.removeItem("local-agent-online-history:" + id);
      if (id === active) resetConversation();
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

  const resetConversation = (target: OnlineTarget | null = null) => {
    if (pending.current || uploadingDocs || uploadingImage) return;
    setOnlineTarget(target);
    setActive(null); setMessages([]); setSteps([]); setLastMode(""); setError("");
    restoreDraft(null, target);
  };

  const send = async ({ confirmed = false, retry }: { confirmed?: boolean; retry?: string } = {}) => {
    const typed = (retry ?? input).trim();
    const imagesToSend = attachedImages;
    if ((!typed && !imagesToSend.length) || pending.current || !displayedModel) return;
    let consent: string | undefined;
    if (onlineTarget) {
      if (!onlineProfile) return;
      if (attachedDocs.length || imagesToSend.length || stagedFiles.length) {
        setError("在线对话只支持文本，请移除附件。");
        return;
      }
      consent = onlineConsent(onlineTarget, onlineProfile.base_url);
      const alreadyConfirmed = active &&
        sessionStorage.getItem("local-agent-online-consent:" + active) === consent;
      if (!confirmed && !alreadyConfirmed) { setConfirmOnline({ retry }); return; }
    }
    if (imagesToSend.length && !supportsVision) {
      setError("当前模型不支持图片识别，请切换到标注「识图」的模型（如 qwen4）或移除图片。");
      return;
    }
    const text = typed || "请描述这张图片的内容。";
    if (stagedFiles.length) { setError("先上传或取消待上传的资料"); return; }
    if (docsIndexing) { setError("资料还在索引，完成后才能基于它提问。"); return; }
    pending.current = true;
    const abort = new AbortController();
    controller.current = abort;
    let key = active;
    let accepted = false;
    const userId = -Date.now();
    const assistantId = userId - 1;
    if (retry === undefined) setInput("");
    setError(""); setBusy(true); setSteps([]);
    setAttachedImages([]);
    setMessages(previous => [...previous,
      { id: userId, role: "user", content: text, status: "complete", image_ids: imagesToSend.map(img => img.image_id) },
      { id: assistantId, role: "assistant", content: "", thinking: "", status: "generating", model: displayedModel }]);
    const update = (fn: (message: SavedMessage) => SavedMessage) =>
      setMessages(previous => previous.map(m => m.id === assistantId ? fn(m) : m));
    try {
      const handleEvent = (event: StreamEvent) => {
        if (event.type === "meta" && event.conversation_id) {
          accepted = true;
          if (retry === undefined) drafts.delete(scope);
          key = event.conversation_id; setActive(key);
          if (consent) sessionStorage.setItem("local-agent-online-consent:" + key, consent);
          if (event.mode) setLastMode(event.mode);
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
      };
      if (onlineTarget) {
        await streamOnlineChat(onlineTarget, text, key, handleEvent, abort.signal, includeHistory);
      } else {
        await streamChat({
          message: text, model, conversation_id: key,
          ...(!key && project ? { project_id: project } : {}),
          mode: "auto", temperature,
          reasoning: effort !== "off",
          reasoning_effort: effort,
          ...(maxOutput !== null ? { max_output_tokens: maxOutput } : {}),
          use_memory: useMemory,
          top_k: retrievalTopK,
          ...(topP !== null ? { top_p: topP } : {}),
          ...(samplingTopK !== null ? { sampling_top_k: samplingTopK } : {}),
          ...(repeatPenalty !== null ? { repeat_penalty: repeatPenalty } : {}),
          ...(seed !== null ? { seed } : {}),
          document_ids: attachedDocs.map(doc => doc.document_id),
          ...(imagesToSend.length ? { image_ids: imagesToSend.map(img => img.image_id) } : {}),
        }, handleEvent, abort.signal);
      }
    } catch (e) {
      if (abort.signal.aborted && accepted) update(m => ({ ...m, status: "interrupted" }));
      else {
        const detail = abort.signal.aborted ? "" : e instanceof Error ? e.message : "请求失败";
        setError(detail); update(m => ({ ...m, status: "error", error: detail }));
        if (!accepted) {
          if (retry === undefined) setInput(typed);
          setAttachedImages(imagesToSend);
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
      if (onlineTarget) void refreshProviders().catch(() => {});
      controller.current = null; pending.current = false; setBusy(false);
    }
  };

  const exportMarkdown = () => {
    const content = messages.map(m => `## ${m.role === "user" ? "用户" : "助手"}\n\n${m.content}`).join("\n\n");
    const url = URL.createObjectURL(new Blob([content], { type: "text/markdown;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url; a.download = "local-agent-chat.md"; a.click(); URL.revokeObjectURL(url);
  };

  const lastReply = messages[messages.length - 1];
  const lastQuestion = messages[messages.length - 2];
  const canRetryOnline = !!onlineTarget && lastQuestion?.role === "user" &&
    lastReply?.role === "assistant" && ["error", "interrupted"].includes(lastReply.status);

  const activeTitle = conversations.find(c => c.conversation_id === active)?.title || "新对话";
  const currentEffort: Effort = effort;
  const effortLabel = EFFORT_OPTIONS.find(item => item.value === currentEffort)?.label ?? currentEffort;
  const maxOutputValue = maxOutput === null ? "auto" : String(maxOutput);
  const maxOutputLabel = MAX_OUTPUT_OPTIONS.find(item => item.value === maxOutputValue)?.label ?? maxOutputValue;
  const onlineGroups = onlineProviders.filter(p => p.status === "configured" && p.profile?.models.length);
  const onlineModelGroups = onlineGroups.map(provider => {
    const sameService = onlineTarget?.provider_id === provider.provider_id &&
      onlineTarget.revision === provider.revision;
    return <div key={provider.provider_id}>
      <div className="model-picker-meta">在线 · {provider.profile?.display_name}
        {active && !sameService ? " · 新开对话" : ""}
      </div>
      {provider.profile?.models.map(id => {
        const selected = sameService && onlineTarget?.model === id;
        return <button key={id} type="button" className={`model-picker-item${selected ? " selected" : ""}`}
          aria-pressed={selected} disabled={busy || uploadingDocs || uploadingImage}
          onClick={() => {
            const next = { provider_id: provider.provider_id, revision: provider.revision, model: id };
            if (sameService) setOnlineTarget(next);
            else resetConversation(next);
            setModelMenuOpen(false);
            focusInput();
          }}>
          <span className="model-picker-check">{selected ? "✓" : ""}</span>
          <span className="model-picker-name">{id}</span>
        </button>;
      })}
    </div>;
  });
  const modelPicker = (
    <div className="model-picker">
      <div className="model-picker-list">
        {onlineTarget && active ? <>
          {onlineModelGroups}
          <Button type="text" size="small" onClick={() => { resetConversation(); setModelMenuOpen(false); }}>
            新开本地对话
          </Button>
        </> : <>
          <div className="model-picker-meta">本机 · Ollama</div>
          {(models?.available ?? []).map(item => (
            <button key={item.name} type="button"
              className={`model-picker-item${item.name === model && !onlineTarget ? " selected" : ""}`}
              aria-pressed={item.name === model && !onlineTarget}
              onClick={() => { if (onlineTarget) resetConversation(); setModel(item.name); }}>
              <span className="model-picker-check">{item.name === model && !onlineTarget ? "✓" : ""}</span>
              <span className="model-picker-name">{item.name}</span>
            </button>
          ))}
          {!onlineGroups.length && <div className="model-picker-meta">
            <div>在线模型</div>
            <Link to="/providers" onClick={() => setModelMenuOpen(false)}>
              {onlineProviders.some(p => p.status === "missing_key" && p.profile?.models.length)
                ? "已保存模型，去补填 API Key"
                : "去模型服务配置在线模型"}
            </Link>
          </div>}
          {onlineModelGroups}
        </>}
      </div>
      <div className="model-picker-detail">
        {onlineTarget ? <>
          <div className="model-picker-detail-title" style={{ overflowWrap: "anywhere" }}>{displayedModel}</div>
          <div className="model-picker-meta">
            在线 · {onlineProfile?.display_name ?? "服务不可用"} · 纯文本
          </div>
          {onlineProfile && <div className="model-picker-section">
            <div className="model-picker-row">
              <span>请求输出上限</span>
              {/* Matches MAX_OUTPUT_TOKENS in backend/app/online_chat.py. */}
              <span className="model-picker-value">4,096 tokens</span>
            </div>
            <div className="model-picker-row">
              <span>发送范围</span>
              <span className="model-picker-value">{includeHistory ? "本轮文字及近期历史" : "仅本轮文字"}</span>
            </div>
          </div>}
          {active && <p>同一服务的模型可在此对话里切换。选择其他服务会新开对话。</p>}
        </> : model ? <>
          <div className="model-picker-detail-title">{model}</div>
          {currentModelCapabilities.length > 0 && <div className="model-picker-caps">
            {currentModelCapabilities.map(cap => <span key={cap} className={`model-picker-cap${cap === "vision" ? " vision" : ""}`}>{CAP_LABELS[cap] ?? cap}</span>)}
          </div>}
          <div className="model-picker-section">
            <div className="model-picker-row">
              <span>思考强度</span><span className="model-picker-value">{effortLabel}</span>
            </div>
            <div className="model-picker-options">
              {EFFORT_OPTIONS.map(option => (
                <button key={option.value} type="button"
                  className={`model-picker-option${currentEffort === option.value ? " active" : ""}`}
                  onClick={() => { setEffort(option.value); setPreset("custom"); }}>
                  {option.label}
                </button>
              ))}
            </div>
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
        </> : <div className="model-picker-detail-title">先选择模型</div>}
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
      <div className="settings-field">
        <span>工作模式</span>
        <small className="muted">自动判断：普通对话 / 资料检索 / 只读工具调用（当前：{lastMode ? MODE_LABELS[lastMode] : "尚未判断"}）</small>
      </div>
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
        <Slider aria-label="创造性" min={0} max={1} step={0.1} value={temperature} disabled={busy}
          onChange={v => { setTemperature(v); setPreset("custom"); }} tooltip={{ open: undefined }} />
      </label>
      <Collapse
        size="small" ghost className="settings-advanced"
        items={[{
          key: "advanced", label: "高级参数",
          children: <div className="settings-advanced-body">
            <div className="settings-row-switch">
              <span>参考项目记忆</span>
              <Switch size="small" checked={useMemory} disabled={busy} onChange={setUseMemory} />
            </div>
            <label className="settings-field">
              <span>知识库检索条数</span>
              <Select aria-label="知识库检索条数" size="small" value={retrievalTopK} disabled={busy}
                onChange={setRetrievalTopK} style={{ width: 80 }}
                options={[1, 2, 3, 4, 5, 6].map(n => ({ value: n, label: String(n) }))} />
              <small className="muted">自动检索资料时生效</small>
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
          <OverflowTooltip text={chat.title} placement="right" className="history-tip">
            <button className="history-open" disabled={busy} onClick={() => void open(chat.conversation_id)}>{chat.title}</button>
          </OverflowTooltip>
          <Dropdown menu={conversationMenu(chat.conversation_id)} trigger={["click"]} placement="bottomRight">
            <Button className="conversation-more" type="text" size="small" aria-label="会话操作" disabled={busy} icon={<EllipsisOutlined />} />
          </Dropdown>
        </div>
      ))}
    </aside></SidebarContent>

    <section className={`chat${!messages.length ? " chat-empty" : ""}`}>
      <header className="work-header">
        <Tooltip title="新开对话">
          <Button type="text" aria-label="新开对话" disabled={busy} icon={<PlusOutlined />}
            onClick={() => resetConversation()} />
        </Tooltip>
        <div>
          <OverflowTooltip text={activeTitle} className="work-title-tip"><strong>{activeTitle}</strong></OverflowTooltip>
          <small>{onlineTarget ? "在线纯文本 · " : !active && `项目：${project ? projects.find(p => p.project_id === project)?.name || project : "无项目"} · `}AI 生成可能有误，请核实</small>
        </div>
        {!onlineTarget && <Popover
          open={settingsOpen}
          onOpenChange={setSettingsOpen}
          trigger="click"
          placement="bottomRight"
          content={settings}
          arrow={false}
        >
          <Button type="text" aria-label="对话设置" icon={<SettingOutlined />} />
        </Popover>}
      </header>

      {!onlineTarget && models?.status === "unavailable" && <Alert type="error" showIcon message={models.error} style={{ margin: "8px 22px 0" }} />}
      {onlineTarget && !onlineProfile && <Alert type="warning" showIcon
        message={onlineProvider?.revision === onlineTarget.revision && onlineProvider.status === "missing_key"
          ? "该在线会话缺少 API Key。补填密钥后可继续原会话。"
          : "绑定的在线服务已停用、删除或变更配置。历史记录可继续查看。"}
        action={<Link to={`/providers?provider=${encodeURIComponent(onlineTarget.provider_id)}`}>查看模型服务</Link>}
        style={{ margin: "8px 22px 0" }} />}
      {error && <Alert type="error" showIcon closable message={error} onClose={() => setError("")} style={{ margin: "8px 22px 0" }} />}

      <div className="messages" aria-live="polite">
        {messages.map(message => (
          <div key={message.id} id={`message-${message.id}`} className={`message-anchor ${message.role}`}>
            <MessageBubble message={message}
              onEdit={busy || message.role !== "user" ? undefined : content => {
                setInput(content); setError("");
                requestAnimationFrame(() => {
                  const element = document.getElementById("chat-input") as HTMLTextAreaElement | null;
                  element?.focus();
                  element?.setSelectionRange(content.length, content.length);
                });
              }} />
          </div>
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

      <div className={`composer${!messages.length ? " composer-hero" : ""}`}>
        {!messages.length && (
          <div className="new-chat-hero">
            {onlineTarget ? <>
              <h1>在线对话</h1>
              <p>{onlineProfile?.display_name ?? "在线服务"} · {displayedModel}</p>
            </> : <>
              <h1>local-agent <span>随时开工</span></h1>
              <p>本地运行 · 数据不出本机 · 自动判断查资料与调用工具</p>
            </>}
          </div>
        )}
        {!messages.length && !onlineTarget && (
          <div className="new-chat-chips" role="group" aria-label="场景预设">
            {HOME_SCENARIOS.map(scenario => (
              <button key={scenario.key} type="button" className="scenario-chip" disabled={busy}
                onClick={() => applyScenario(scenario)}>
                <span className="scenario-chip-icon">{scenario.icon}</span>{scenario.label}
              </button>
            ))}
          </div>
        )}
        {stagedFiles.length > 0 && (
          <div className="attach-tray">
            <div className="attach-files">
              <strong>待上传 {stagedFiles.length} 个文件</strong>
              <OverflowTooltip text={stagedFiles.map(file => file.name).join("、")}>
                <span>{stagedFiles.slice(0, 3).map(file => file.name).join("、")}{stagedFiles.length > 3 ? " 等" : ""}</span>
              </OverflowTooltip>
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

        {attachedImages.length > 0 && (
          <div className="attached-images">
            <span className="attached-label">本次图片</span>
            {attachedImages.map(img => (
              <div key={img.image_id} className="attached-image-item">
                <img src={img.url} alt={img.filename} />
                <OverflowTooltip text={img.filename}><span>{img.filename}</span></OverflowTooltip>
                <Button size="small" type="text" aria-label={`移除${img.filename}`} icon={<CloseOutlined />}
                  disabled={busy} onClick={() => setAttachedImages(previous => previous.filter(item => item.image_id !== img.image_id))} />
              </div>
            ))}
            {!supportsVision && <span className="muted">当前模型不支持图片，请切换模型或移除</span>}
          </div>
        )}

        {attachedDocs.length > 0 && (
          <div className="attached-docs">
            <span className="attached-label">本次资料</span>
            {attachedDocs.map(doc => (
              <OverflowTooltip key={doc.document_id} text={doc.error || doc.title} className="doc-tip">
                <Tag
                  color={docTagColor[doc.status]}
                  closable={!busy}
                  onClose={e => { e.preventDefault(); removeAttachment(doc.document_id); }}
                  closeIcon={<span aria-label={`移除${doc.title}`}>×</span>}
                >
                  {doc.title} · {docStatuses[doc.status] || doc.status}{doc.status === "indexing" ? ` ${doc.indexed_chunks}/${doc.chunk_count}` : ""}
                </Tag>
              </OverflowTooltip>
            ))}
          </div>
        )}

        {canRetryOnline && !busy && <Button type="link" size="small" disabled={!onlineProfile}
          onClick={() => void send({ retry: lastQuestion.content })}>重试上一问</Button>}
        <div className="composer-box"
          onDragOver={e => e.preventDefault()}
          onDrop={e => { e.preventDefault(); if (!busy) pickFiles(e.dataTransfer.files); }}>
          <Input.TextArea
            id="chat-input"
            aria-label="消息"
            variant="borderless"
            value={input}
            disabled={busy}
            onPaste={e => {
              if (!onlineTarget && e.clipboardData.files.length && !busy) {
                e.preventDefault();
                pickFiles(e.clipboardData.files);
              }
            }}
            onChange={e => setInput(e.target.value)}
            onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(); } }}
            maxLength={onlineTarget ? 32000 : undefined}
            placeholder={onlineTarget ? "输入本轮要发给在线模型的文字" : "发消息，或点击 ＋ 上传资料 / 图片"}
            autoSize={{ minRows: 2, maxRows: 8 }}
          />
          <div className="composer-bar">
            {!onlineTarget && <><input ref={fileInput} className="visually-hidden" type="file" multiple
              accept={UPLOAD_ACCEPT}
              disabled={busy || uploadingDocs || uploadingImage}
              onChange={e => { pickFiles(e.target.files); e.target.value = ""; }} />
            <Tooltip title={supportsVision ? "上传资料或图片" : "上传资料（当前模型不支持图片识别）"}>
              <Button className="composer-add" type="text" shape="circle" aria-label="上传资料或图片"
                icon={<PlusOutlined />} loading={uploadingDocs || uploadingImage}
                disabled={busy || uploadingDocs || uploadingImage}
                onClick={() => fileInput.current?.click()} />
            </Tooltip></>}
            <span className="composer-spacer" />
            <Popover
              open={modelMenuOpen}
              onOpenChange={open => {
                setModelMenuOpen(open);
                if (open) {
                  void refreshProviders().catch(() => {});
                }
              }}
              trigger="click"
              placement="topRight"
              arrow={false}
              content={modelPicker}
            >
              <Button size="small" type="text" className="model-chip" disabled={busy} aria-label="选择模型与生成参数">
                <OverflowTooltip text={displayedModel || "暂无模型"} placement="top"><span className="model-chip-name">{displayedModel || "暂无模型"}</span></OverflowTooltip>
                <span className="model-chip-meta">{onlineTarget ? "在线 · 纯文本" : effortLabel + " · " + maxOutputLabel}</span>
                <RightOutlined />
              </Button>
            </Popover>
            {busy
              ? <Tooltip title="停止生成"><Button type="primary" danger shape="circle" className="composer-send" aria-label="停止生成"
                  icon={<StopOutlined />} onClick={() => controller.current?.abort()} /></Tooltip>
              : <Tooltip title="发送（Enter）"><Button type="primary" shape="circle" className="composer-send" aria-label="发送"
                  icon={<ArrowUpOutlined />}
                  disabled={(!input.trim() && attachedImages.length === 0) || !displayedModel || (!!onlineTarget && !onlineProfile) || uploadingDocs || uploadingImage || stagedFiles.length > 0 || docsIndexing || (attachedImages.length > 0 && !supportsVision)}
                  onClick={() => void send()} /></Tooltip>}
          </div>
        </div>
        <div className="composer-meta">
          {onlineTarget ? <>
            <span><span className="meta-dot" aria-hidden="true" />在线 · {onlineProfile?.display_name ?? "服务不可用"} · {includeHistory ? "携带近期历史" : "仅发送本轮文字"}</span>
            {active && onlineProfile && <label className="row-gap">
              <Switch size="small" checked={includeHistory} disabled={busy} aria-label="携带本会话历史"
                onChange={checked => { if (checked) setConfirmHistory(true); else setHistoryPermission(false); }} />
              携带本会话历史
            </label>}
          </> : <>
          <span><span className="meta-dot" aria-hidden="true" />本地运行</span>
          {project && <span>项目：{projects.find(p => p.project_id === project)?.name || project}</span>}
          <span>自动判断 · 资料检索 / 只读工具</span>
          {docsIndexing && <span className="composer-indexing"><LoadingOutlined /> 资料索引中</span>}
          {attachedDocs.length > 0 && <span>资料 {attachedDocs.length} 份</span>}
          {attachedImages.length > 0 && <span>图片 {attachedImages.length} 张</span>}
          </>}
        </div>
        {!messages.length && !onlineTarget && (
          <div className="new-chat-suggestions" aria-label="示例提问">
            {HOME_SUGGESTIONS.map(text => (
              <button key={text} type="button" className="suggestion-link" disabled={busy}
                onClick={() => { setInput(text); focusInput(); }}>
                {text}
              </button>
            ))}
          </div>
        )}
      </div>
    </section>

    <aside className={`chat-summary${messages.length ? "" : " chat-summary-hidden"}`}>
      <header className="summary-heading">对话摘要</header>
      <div className="summary-block">
        <h3>问题目录</h3>
        {messages.filter(m => m.role === "user").length === 0 && <p className="summary-sub">还没有提问。</p>}
        {messages.filter(m => m.role === "user").map((m, i) => (
          <OverflowTooltip key={m.id} text={`${i + 1}. ${m.content}`} placement="left" className="question-tip">
            <button className="question-link"
              onClick={() => document.getElementById(`message-${m.id}`)?.scrollIntoView({ behavior: "smooth", block: "start" })}>
              {i + 1}. {m.content}
            </button>
          </OverflowTooltip>
        ))}
      </div>
      {!onlineTarget && <div className="summary-block">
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
      </div>}
      <div className="summary-block">
        <h3>当前对话</h3>
        <p className="summary-title">{activeTitle}</p>
        {onlineTarget ? <p className="summary-sub">{messages.length} 条消息 · 在线模型 {displayedModel}</p> : <>
        <p className="summary-sub">{messages.length} 条消息 · 自动路由：{lastMode ? MODE_LABELS[lastMode] : "尚未判断"}</p>
        <p className="summary-sub">模型 {model || "—"}</p>
        <p className="summary-sub">资料 {attachedDocs.length ? attachedDocs.map(doc => doc.title).join("、") : "未附加（检索全部知识库）"}</p>
        <p className="summary-sub">图片 {attachedImages.length ? `${attachedImages.length} 张待发送` : "未附加"}</p></>}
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
        <p className="summary-sub">{onlineTarget ? "历史保存在本机。开启携带历史后，只向已确认的服务发送本会话近期已完成的文字问答。" : "仅连本机模型与本地索引，不外发数据。Agent 模式下的文件改动需你确认。"}</p>
      </div>
    </aside>

    <Modal
      open={!!confirmOnline && !!onlineProfile}
      title="发送到在线模型？"
      okText="确认发送"
      cancelText="取消"
      onCancel={() => setConfirmOnline(null)}
      onOk={() => {
        if (!confirmOnline) return;
        const { retry } = confirmOnline;
        setConfirmOnline(null);
        void send({ confirmed: true, retry });
      }}
    >
      <p>{onlineProfile?.display_name} · {displayedModel}</p>
      <p style={{ overflowWrap: "anywhere" }}>{onlineProfile?.base_url}/chat/completions</p>
      <p>确认后，此会话可以向该服务发送本轮文字，可能产生费用。携带本会话历史需要单独开启。</p>
    </Modal>
    <Modal
      open={confirmHistory && !!historyScope}
      title="向在线服务发送本会话历史？"
      okText="允许携带历史"
      cancelText="取消"
      onCancel={() => setConfirmHistory(false)}
      onOk={() => setHistoryPermission(true)}
    >
      <p style={{ overflowWrap: "anywhere" }}>{onlineProfile?.display_name} · {onlineProfile?.base_url}</p>
      <p>开启后，每轮会发送本会话最近已完成的纯文本问答，最多 8 轮、合计 12 KB。换用同一服务的其他模型时继续生效。</p>
      <p>授权只用于当前标签页中的这个会话，可随时关闭。附件、知识库、记忆和工具结果保留在本机。</p>
    </Modal>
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
