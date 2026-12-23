import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { DragEvent, KeyboardEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { Alert, App, Button, Collapse, Input, Modal, Pagination, Spin, Tag, Tooltip } from "antd";
import {
  DeleteOutlined,
  EditOutlined,
  FileTextOutlined,
  InboxOutlined,
  ReloadOutlined,
  SearchOutlined,
  UploadOutlined,
} from "@ant-design/icons";
import { latestRequest } from "../api/latestRequest";
import {
  deleteDocument,
  getDocument,
  getDocumentChunk,
  listDocuments,
  reindexDocument,
  renameDocument,
  uploadDocument,
} from "../api/client";
import type { DocumentMeta, DocumentPreview } from "../api/types";

const PAGE_SIZE = 20;
const ACCEPT_TYPES = ".md,.markdown,.txt,.log,.toml,.ini,.cfg,.conf,.properties,.json,.jsonl,.csv,.tsv,.yaml,.yml,.xml,.html,.htm,.xlsx,.docx,.pptx,.pdf,.py,.js,.jsx,.ts,.tsx,.java,.go,.rs,.c,.cpp,.h,.hpp,.cs,.rb,.php,.swift,.kt,.kts,.sql,.sh,.bash,.zsh,.css,.scss,.less,.vue,.svelte";
const labels: Record<string, string> = { pending: "待索引", indexing: "索引中", ready: "可检索", error: "索引失败", deleting: "删除中" };

function sourceNames(doc: DocumentMeta) {
  if (!doc.source_names) return [];
  try {
    const parsed = JSON.parse(doc.source_names);
    if (Array.isArray(parsed)) return parsed.map(String).filter(Boolean);
    return parsed ? [String(parsed)] : [];
  } catch {
    return [doc.source_names];
  }
}

function fileBadge(doc: DocumentMeta) {
  const raw = `${sourceNames(doc).join(" ")} ${doc.source_path || ""} ${doc.title || ""}`.toLowerCase();
  const match = raw.match(/\.([a-z0-9]+)(?:[,\s]|$)/);
  const ext = match?.[1] || "";
  if (ext === "md" || ext === "markdown") return { label: "MD", tone: "md" };
  if (ext === "pdf") return { label: "PDF", tone: "pdf" };
  if (["docx", "xlsx", "pptx"].includes(ext)) return { label: ext.toUpperCase(), tone: "office" };
  if (["json", "jsonl", "csv", "tsv", "yaml", "yml", "xml"].includes(ext)) return { label: ext.toUpperCase().slice(0, 4), tone: "data" };
  if (["py", "js", "jsx", "ts", "tsx", "java", "go", "rs", "c", "cpp", "h", "hpp", "cs", "rb", "php", "swift", "kt", "kts", "sql", "sh", "bash", "zsh", "css", "scss", "less", "vue", "svelte"].includes(ext)) return { label: ext.toUpperCase().slice(0, 4), tone: "code" };
  return { label: (ext || "TXT").toUpperCase().slice(0, 4), tone: "text" };
}

function formatSize(bytes: number) {
  if (!bytes) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10240 ? 1 : 0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function documentMeta(doc: DocumentMeta) {
  const size = doc.char_count ? `${doc.char_count.toLocaleString()} 字` : formatSize(doc.byte_size);
  return doc.segment_count ? `${size} · ${doc.segment_count} 段` : size;
}

export default function DocumentsPage() {
  const { modal, message } = App.useApp();
  const [documents, setDocuments] = useState<DocumentMeta[]>([]);
  const [preview, setPreview] = useState<DocumentPreview | null>(null);
  const [windowTarget, setWindowTarget] = useState<string | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [dragActive, setDragActive] = useState(false);
  const [renaming, setRenaming] = useState<DocumentMeta | null>(null);
  const [renameTitle, setRenameTitle] = useState("");
  const [error, setError] = useState("");
  const [params] = useSearchParams();
  const refresh = useCallback(async () => { setDocuments((await listDocuments()).documents); }, []);
  const previewGate = useRef(latestRequest());
  const [previewLoading, setPreviewLoading] = useState(false);
  const selected = useRef<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const openPage = useCallback(async (id: string, offset = 0) => {
    const ticket = previewGate.current.begin();
    selected.current = id; setActiveId(id); setPreview(null); setPreviewLoading(true); setError(""); setWindowTarget(null);
    try { const result = await getDocument(id, offset, PAGE_SIZE); if (previewGate.current.current(ticket)) setPreview(result); }
    catch (e) { if (previewGate.current.current(ticket)) setError("来源不可用：文档可能已删除，或本地服务暂时不可用。" + (e instanceof Error ? " " + e.message : "")); }
    finally { if (previewGate.current.current(ticket)) setPreviewLoading(false); }
  }, []);

  const openChunk = useCallback(async (id: string, chunkId: string) => {
    const ticket = previewGate.current.begin();
    selected.current = id; setActiveId(id); setPreview(null); setPreviewLoading(true); setError(""); setWindowTarget(chunkId);
    try {
      const result = await getDocumentChunk(id, chunkId);
      if (previewGate.current.current(ticket)) {
        setPreview({ document: result.document, segments: result.segments, chunks: result.chunks, offset: 0, limit: result.chunks.length, chunk_total: result.chunk_total });
      }
    } catch (e) { if (previewGate.current.current(ticket)) setError("引用片段不可用：文档可能已删除，或本地服务暂时不可用。" + (e instanceof Error ? " " + e.message : "")); }
    finally { if (previewGate.current.current(ticket)) setPreviewLoading(false); }
  }, []);

  useEffect(() => () => previewGate.current.invalidate(), []);
  useEffect(() => {
    void refresh().catch(e => setError(e.message));
    const timer = setInterval(() => void refresh().catch(() => undefined), 2000);
    return () => clearInterval(timer);
  }, [refresh]);
  useEffect(() => {
    const id = params.get("id");
    if (!id) return;
    const chunk = params.get("chunk");
    if (chunk) void openChunk(id, chunk);
    else void openPage(id, 0);
  }, [params, openPage, openChunk]);

  useEffect(() => {
    if (preview && windowTarget) document.getElementById(windowTarget)?.scrollIntoView({ block: "center" });
  }, [preview, windowTarget]);

  const upload = async (files: FileList | null) => {
    if (!files) return;
    const list = Array.from(files);
    if (!list.length) return;
    setBusy(true); setError("");
    try {
      for (const file of list) await uploadDocument(file);
      message.success(list.length > 1 ? `已导入 ${list.length} 个文件，正在建立索引` : "文件已导入，正在建立索引");
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : "上传失败"); }
    finally { setBusy(false); }
  };

  const remove = (id: string) => modal.confirm({
    title: "删除此文件？",
    content: "文件和本地检索索引将一并删除，无法恢复。",
    okText: "删除", okButtonProps: { danger: true }, cancelText: "取消",
    onOk: async () => {
      try {
        await deleteDocument(id);
        if (selected.current === id) {
          previewGate.current.invalidate(); selected.current = null; setActiveId(null);
          setPreview(null); setWindowTarget(null); setPreviewLoading(false);
        }
        message.success("文件已删除");
        await refresh();
      } catch (e) { setError(e instanceof Error ? e.message : "删除失败"); }
    },
  });

  const openRename = (doc: DocumentMeta) => { setRenaming(doc); setRenameTitle(doc.title); };
  const saveRename = async () => {
    const title = renameTitle.trim();
    if (!renaming || !title) return;
    try {
      await renameDocument(renaming.document_id, title);
      if (preview?.document.document_id === renaming.document_id) {
        setPreview({ ...preview, document: { ...preview.document, title } });
      }
      message.success("文件已重命名");
      setRenaming(null);
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : "重命名失败"); }
  };

  const readyCount = documents.filter(doc => doc.status === "ready").length;
  const totalChunks = documents.reduce((sum, doc) => sum + (doc.chunk_count || 0), 0);
  const totalBytes = documents.reduce((sum, doc) => sum + (doc.byte_size || 0), 0);
  const filteredDocs = useMemo(() => {
    const keyword = query.trim().toLowerCase();
    if (!keyword) return documents;
    return documents.filter(doc => `${doc.title} ${sourceNames(doc).join(" ")}`.toLowerCase().includes(keyword));
  }, [documents, query]);

  const openFilePicker = () => { if (!busy) fileInput.current?.click(); };
  const onUploadKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); openFilePicker(); }
  };
  const onDragOver = (event: DragEvent<HTMLDivElement>) => {
    if (busy) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    setDragActive(true);
  };
  const onDragLeave = (event: DragEvent<HTMLDivElement>) => {
    if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragActive(false);
  };
  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragActive(false);
    if (busy) return;
    void upload(event.dataTransfer.files);
  };

  const offsetPage = preview ? Math.floor(preview.offset / PAGE_SIZE) + 1 : 1;
  const previewBadge = preview ? fileBadge(preview.document) : null;
  const previewSources = preview ? sourceNames(preview.document) : [];

  return (
    <section className="page knowledge-page">
      <header className="page-head knowledge-head">
        <div className="knowledge-head-copy">
          <div className="knowledge-eyebrow"><span className="eyebrow-dot" />KNOWLEDGE BASE</div>
          <h1>本地知识库</h1>
          <p>导入本地资料，自动切片与检索；对话中的引用可以回跳到原文。</p>
        </div>
        <div className="knowledge-stats" aria-label="知识库概览">
          <div className="knowledge-stat"><b>{documents.length}</b><span>份文档</span></div>
          <div className="knowledge-stat"><b>{readyCount}</b><span>可检索</span></div>
          <div className="knowledge-stat"><b>{totalChunks}</b><span>个片段</span></div>
          <div className="knowledge-stat"><b>{formatSize(totalBytes)}</b><span>本地占用</span></div>
        </div>
      </header>

      {error && <Alert type="error" showIcon message={error} className="knowledge-alert" />}

      <div className="knowledge-layout">
        <aside className="document-list knowledge-panel" aria-label="文档列表">
          <div className="knowledge-panel-head">
            <div>
              <h2>资料文件</h2>
              <p>支持 Markdown、PDF、Office、代码与文本</p>
            </div>
            <span className="panel-count">{documents.length}</span>
          </div>

          <div
            className={`upload-zone${dragActive ? " is-dragging" : ""}${busy ? " is-busy" : ""}`}
            role="button"
            tabIndex={0}
            aria-label="导入文档"
            onClick={openFilePicker}
            onKeyDown={onUploadKeyDown}
            onDragOver={onDragOver}
            onDragLeave={onDragLeave}
            onDrop={onDrop}
          >
            <div className="upload-icon"><InboxOutlined /></div>
            <div className="upload-copy">
              <strong>{busy ? "正在上传并建立索引…" : dragActive ? "松开即可导入" : "拖拽文件到这里"}</strong>
              <span>或点击选择文件，支持多文件批量导入</span>
              <small>单文件最大 32 MB</small>
            </div>
            <Button
              type="primary"
              icon={<UploadOutlined />}
              loading={busy}
              onClick={event => { event.stopPropagation(); openFilePicker(); }}
            >
              {busy ? "上传中…" : "选择文件"}
            </Button>
            <input
              ref={fileInput}
              aria-label="导入文档"
              type="file"
              multiple
              accept={ACCEPT_TYPES}
              disabled={busy}
              className="visually-hidden"
              onClick={event => event.stopPropagation()}
              onChange={e => { void upload(e.target.files); e.target.value = ""; }}
            />
          </div>

          {documents.length > 0 && (
            <div className="document-filter">
              <Input
                allowClear
                prefix={<SearchOutlined />}
                aria-label="搜索文档"
                placeholder="搜索文档名称…"
                value={query}
                onChange={e => setQuery(e.target.value)}
              />
            </div>
          )}

          <div className="document-list-body">
            {!documents.length ? (
              <div className="knowledge-empty-list">
                <div className="empty-icon"><FileTextOutlined /></div>
                <strong>还没有导入资料</strong>
                <p>上传文件后即可在对话中开启知识库问答。</p>
              </div>
            ) : !filteredDocs.length ? (
              <div className="knowledge-empty-list compact">
                <div className="empty-icon"><SearchOutlined /></div>
                <strong>没有匹配的文档</strong>
                <p>换个关键词试试，或清空搜索条件。</p>
              </div>
            ) : filteredDocs.map(doc => {
              const badge = fileBadge(doc);
              const isSelected = activeId === doc.document_id;
              return (
                <article className={`document-item${isSelected ? " selected" : ""}`} key={doc.document_id}>
                  <div className="doc-main">
                    <span className={`file-badge tone-${badge.tone}`}>{badge.label}</span>
                    <div className="doc-info">
                      <button className="doc-title" title={doc.title} onClick={() => void openPage(doc.document_id, 0)}>{doc.title}</button>
                      <div className="doc-meta-line">
                        <Tag className={`doc-status status-${doc.status}`}><i />{labels[doc.status] || doc.status}</Tag>
                        <span className="doc-meta-text">{doc.indexed_chunks}/{doc.chunk_count} 片段 · {documentMeta(doc)}</span>
                      </div>
                    </div>
                    <div className="document-item-actions">
                      <Tooltip title="重命名">
                        <Button size="small" type="text" aria-label="重命名" icon={<EditOutlined />} onClick={() => openRename(doc)} />
                      </Tooltip>
                      <Tooltip title="重建索引">
                        <Button
                          size="small"
                          type="text"
                          aria-label="重建索引"
                          icon={<ReloadOutlined />}
                          disabled={doc.status === "indexing" || doc.status === "pending"}
                          onClick={() => void reindexDocument(doc.document_id).then(refresh).catch(e => setError(e.message))}
                        />
                      </Tooltip>
                      <Tooltip title="删除文档">
                        <Button size="small" type="text" danger aria-label="删除文档" icon={<DeleteOutlined />} onClick={() => remove(doc.document_id)} />
                      </Tooltip>
                    </div>
                  </div>
                  {doc.error && <Alert type="error" showIcon message={doc.error} className="doc-error" />}
                </article>
              );
            })}
          </div>
        </aside>

        <section className="document-preview knowledge-panel" aria-label="原文与来源">
          {previewLoading ? (
            <div className="preview-state">
              <Spin size="large" />
              <p>正在读取原文…</p>
            </div>
          ) : preview ? (
            <div className="preview-content">
              <div className="preview-head">
                <div className="preview-head-main">
                  {previewBadge && <span className={`file-badge tone-${previewBadge.tone}`}>{previewBadge.label}</span>}
                  <div className="preview-title">
                    <h3>{preview.document.title}</h3>
                    <p className="muted">
                      {documentMeta(preview.document)} · {preview.chunk_total} 个片段{windowTarget ? " · 已定位到引用片段" : ""}
                    </p>
                  </div>
                </div>
                <div className="preview-tags">
                  <Tag className={`doc-status status-${preview.document.status}`}><i />{labels[preview.document.status] || preview.document.status}</Tag>
                  {previewSources.length > 0 && (
                    <Tag className="source-names-tag" title={previewSources.join(", ")}>
                      {previewSources.length > 1 ? `${previewSources[0]} 等 ${previewSources.length} 个文件` : previewSources[0]}
                    </Tag>
                  )}
                </div>
              </div>

              {preview.segments.length > 0 && (
                <Collapse
                  className="flat-collapse preview-outline"
                  defaultActiveKey={["outline"]}
                  items={[{
                    key: "outline",
                    label: `目录 · ${preview.segments.length} 段`,
                    children: (
                      <ol className="segment-outline">
                        {preview.segments.map(segment => (
                          <li key={segment.segment_id}>
                            <button className="segment-link" onClick={() => void openPage(preview.document.document_id, segment.chunk_start_order ?? 0)}>
                              {segment.title || `第${segment.ordinal + 1}段`}<small>行 {segment.start_line}–{segment.end_line}</small>
                            </button>
                          </li>
                        ))}
                      </ol>
                    ),
                  }]}
                />
              )}

              <div className="chunk-page-head">
                {windowTarget && preview.chunks.length
                  ? `片段 ${preview.chunks[0].order + 1}–${preview.chunks[preview.chunks.length - 1].order + 1} / ${preview.chunk_total} · 已定位到引用`
                  : `片段 ${preview.chunks.length ? preview.offset + 1 : 0}–${preview.offset + preview.chunks.length} / ${preview.chunk_total}`}
              </div>

              <div className="chunk-list">
                {preview.chunks.map(chunk => (
                  <article key={chunk.chunk_id} id={chunk.chunk_id} className={`source-chunk ${windowTarget === chunk.chunk_id ? "highlighted" : ""}`}>
                    <div className="source-chunk-head">
                      <h4>{chunk.heading || "正文"} <small>行 {chunk.start_line}–{chunk.end_line}</small></h4>
                      <span className="chunk-index">#{chunk.order + 1}</span>
                    </div>
                    <pre className="source-text">{chunk.text}</pre>
                  </article>
                ))}
              </div>

              {!windowTarget
                ? <Pagination
                    size="small"
                    className="chunk-pager"
                    current={offsetPage}
                    pageSize={PAGE_SIZE}
                    total={preview.chunk_total}
                    onChange={page => void openPage(preview.document.document_id, (page - 1) * PAGE_SIZE)}
                    showSizeChanger={false}
                    showTotal={() => `共 ${preview.chunk_total} 个片段`}
                  />
                : <div className="chunk-pager"><Button size="small" onClick={() => void openPage(preview.document.document_id, 0)}>返回分页浏览</Button></div>}
            </div>
          ) : (
            <div className="preview-state preview-empty">
              <div className="preview-empty-icon"><FileTextOutlined /></div>
              <strong>选择左侧文档查看原文结构</strong>
              <p>按片段浏览正文、目录与来源行号；对话中的引用会直接定位到对应片段。</p>
            </div>
          )}
        </section>
      </div>

      <Modal
        open={!!renaming}
        title="重命名文件"
        okText="保存"
        cancelText="取消"
        okButtonProps={{ disabled: !renameTitle.trim() }}
        onCancel={() => setRenaming(null)}
        onOk={() => void saveRename()}
        destroyOnHidden
      >
        <Input
          autoFocus
          aria-label="文件名称"
          placeholder="输入文件名称"
          value={renameTitle}
          maxLength={200}
          onChange={e => setRenameTitle(e.target.value)}
          onPressEnter={() => { if (renameTitle.trim()) void saveRename(); }}
        />
      </Modal>
    </section>
  );
}
