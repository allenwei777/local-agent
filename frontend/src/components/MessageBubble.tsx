import { useEffect, useMemo, useState } from "react";
import { Button, Image as AntImage, Tooltip } from "antd";
import { CheckOutlined, CopyOutlined, EditOutlined } from "@ant-design/icons";
import ReactMarkdown from "react-markdown";
import { Link } from "react-router-dom";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import rehypeHighlight from "rehype-highlight";
import "katex/dist/katex.min.css";
import "highlight.js/styles/github.css";
import RunDetails from "./RunDetails";
import type { SavedMessage } from "../api/types";

const statuses:Record<string,string>={generating:"生成中…",interrupted:"已停止",error:"生成失败"};

function formatMessageTime(value?: string): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  const time = `${pad(date.getHours())}:${pad(date.getMinutes())}`;
  if (date.toDateString() === now.toDateString()) return `今天 ${time}`;
  return `${date.getMonth() + 1}月${date.getDate()}日 ${time}`;
}

function ThinkingBlock({ text, live }: { text: string; live: boolean }) {
  const [open, setOpen] = useState(live);
  useEffect(() => { if (live) setOpen(true); }, [live]);
  return <details className="thinking-box" open={open} onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>{live ? (text ? `思考中…（${text.length} 字）` : "思考中…") : `思考过程 · ${text.length} 字`}</summary>
    <div className="thinking-body">{text}</div>
  </details>;
}

function MessageImages({ ids }: { ids?: string[] }) {
  if (!ids?.length) return null;
  return <div className="message-images">
    {ids.map(id => <AntImage key={id} src={`/api/images/${id}`} alt="消息图片" width={156}
      style={{ borderRadius: 10, objectFit: "cover" }} />)}
  </div>;
}

export default function MessageBubble({ message, onEdit }: { message: SavedMessage; onEdit?: (content: string) => void }) {
  const [copied, setCopied] = useState(false);
  const timeLabel = useMemo(() => formatMessageTime(message.created_at), [message.created_at]);
  const copy = () => {
    void navigator.clipboard.writeText(message.content).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    }).catch(() => setCopied(false));
  };

  if (message.role === "user") {
    return <div className="bubble-wrap user">
      <article className="bubble user" aria-label="你的提问">
        <MessageImages ids={message.image_ids} />
        <ReactMarkdown skipHtml remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[[rehypeKatex,{trust:false,maxExpand:1000}], [rehypeHighlight,{ignoreMissing:true}]]} components={{
          img:({alt})=><span>[图片未联网加载：{alt}]</span>,a:({children})=><span>{children}</span>,
        }}>{message.content}</ReactMarkdown>
      </article>
      <div className="message-actions user-actions">
        {timeLabel && <span className="message-time">{timeLabel}</span>}
        <Tooltip title={copied ? "已复制" : "复制问题"}>
          <Button size="small" type="text" className="msg-action" aria-label="复制问题"
            icon={copied ? <CheckOutlined /> : <CopyOutlined />} onClick={copy} />
        </Tooltip>
        {onEdit && <Tooltip title="编辑后重新提问">
          <Button size="small" type="text" className="msg-action" aria-label="编辑后重新提问"
            icon={<EditOutlined />} onClick={() => onEdit(message.content)} />
        </Tooltip>}
      </div>
    </div>;
  }

  const showAnswer = message.content || !message.thinking;
  return <article className="bubble assistant">
    <div className="message-label">
      <span className="assistant-identity">
        <span className="assistant-dot" aria-hidden="true" />
        <span className="assistant-model">{message.model || "本地助手"}</span>
      </span>
      {message.status !== "complete" && <span className={`message-state ${message.status}`}>{statuses[message.status] || message.status}</span>}
    </div>
    <MessageImages ids={message.image_ids} />
    {message.thinking && <ThinkingBlock text={message.thinking} live={message.status === "generating"} />}
    {showAnswer && <div className="markdown-body"><ReactMarkdown skipHtml remarkPlugins={[remarkGfm,remarkMath]} rehypePlugins={[[rehypeKatex,{trust:false,maxExpand:1000}], [rehypeHighlight,{ignoreMissing:true}]]} components={{
      img:({alt})=><span>[图片未联网加载：{alt}]</span>,a:({children})=><span>{children}</span>,
    }}>{message.content || (message.status === "generating" ? "等待本地模型…" : "")}</ReactMarkdown></div>}
    {message.citations && message.citations.length > 0 && <details className="citation-list">
      <summary>检索来源 · {message.citations.length} 个片段（以回答标号为准）</summary>
      {message.citations.map((c, i) => <div key={c.chunk_id}>
        <Link to={`/documents?id=${c.document_id}&chunk=${encodeURIComponent(c.chunk_id)}`}>[{i + 1}] {c.document_title} · {c.heading}</Link>
        <p>{c.snippet}</p>
      </div>)}
    </details>}
    {message.run_id && <RunDetails id={message.run_id} />}
    {message.error && <p role="alert" className="error">{message.error}</p>}
    <div className="message-actions assistant-actions">
      {message.content && <Tooltip title={copied ? "已复制" : "复制回答"}>
        <Button size="small" type="text" className="msg-action" aria-label="复制回答"
          icon={copied ? <CheckOutlined /> : <CopyOutlined />} onClick={copy} />
      </Tooltip>}
      <span className="message-meta">
        本轮调用 <strong>{message.model || "本地模型"}</strong>
        {(message.prompt_tokens != null || message.completion_tokens != null) && (
          <span className="message-tokens"> · 输入 {message.prompt_tokens ?? 0} / 输出 {message.completion_tokens ?? 0} tokens</span>
        )}
      </span>
    </div>
  </article>;
}
