export interface MemoryItem {memory_id:string;scope:string;project_id?:string|null;kind:string;topic:string;content:string;status:string;revision:number;source_conversation?:string|null;source_message?:number|null;quote?:string;available?:boolean;expires_at?:string|null;}
export interface MemoryProject {project_id:string;name:string;}
export interface Citation {
  document_id: string;
  document_title: string;
  chunk_id: string;
  heading?: string | null;
  snippet: string;
}
export interface StreamEvent {
  type: "meta" | "thinking" | "token" | "citation" | "step" | "done" | "error";
  run_id?: string;
  event?: { seq: number; kind: string; data: Record<string,unknown> };
  conversation_id?: string;
  message_id?: number;
  memory_ids?:string[];
  memory_bytes?:number;
  model?: string;
  mode?: "chat" | "knowledge" | "agent";
  content?: string | null;
  citations?: Citation[] | null;
  error?: string | null;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
}
export interface ModelList {
  llm: string;
  embedding: string;
  available: { name: string; size: number; capabilities?: string[] }[];
  status: "ready" | "unavailable";
  error?: string;
}
export interface OnlineTarget {
  provider_id: string;
  revision: number;
  model: string;
}

export interface Conversation {
  online_target?: OnlineTarget | null;
  project_id?:string|null;
  conversation_id: string;
  title: string;
  updated_at: string;
  document_ids?: string[];
  documents?: DocumentMeta[];
}
export interface SavedMessage {
  id: number;
  role: "user" | "assistant";
  content: string;
  thinking?: string;
  status: string;
  model?: string;
  created_at?: string;
  error?: string;
  citations?: Citation[];
  memory_ids?:string[];
  memory_refs?:MemoryItem[];
  memory_bytes?:number;
  run_id?: string;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  image_ids?: string[];
}
export interface UploadedImage {
  image_id: string;
  filename: string;
  mime: string;
  byte_size: number;
  url: string;
  created_at?: string;
}
export interface DocumentMeta {
  document_id: string;
  title: string;
  source_path?: string | null;
  status: string;
  error?: string | null;
  indexed_chunks: number;
  chunk_count: number;
  byte_size: number;
  char_count?: number;
  segment_count?: number;
  source_names?: string;
  created_at: string;
  updated_at: string;
}
export interface DocumentSegment {
  segment_id: string;
  ordinal: number;
  title?: string | null;
  start_line: number;
  end_line: number;
  char_count: number;
  chunk_start_order?: number | null;
  chunk_end_order?: number | null;
}
export interface DocumentChunk {
  chunk_id: string;
  heading?: string | null;
  text: string;
  order: number;
  start_line: number;
  end_line: number;
  segment_id?: string | null;
}
export type JobStatus = "queued" | "running" | "cancelling" | "completed" | "failed" | "cancelled" | "interrupted";
export interface Job {
  job_id: string;
  instruction: string;
  model: string;
  allow_diagnostics: boolean;
  status: JobStatus;
  summary: string;
  result?: string;
  error?: string | null;
  run_id?: string | null;
  parent_job_id?: string | null;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  events?: {seq:number;kind:string;data:Record<string,unknown>}[];
  citations?: Citation[];
}

export interface PortFacts {
  port:number;protocol:string;listening:boolean;scope:string;
  processes:{pid:number;process:string;listeners:string[]}[];
}
export interface TerminalApproval {
  risk_acknowledged:boolean;high_risk_acknowledged:boolean;network_acknowledged:boolean;
}
export interface TerminalPlan {
  policy_version?:string;goal: string; cwd: string; relative_dir: string; impact: string;
  risk?:string;warnings?:string[];requires_risk_ack?:boolean;requires_high_risk_ack?:boolean;requires_network_ack?:boolean;
  effects?:string[];auto_run?:boolean;
  environment: Record<string,string>;
  steps: { action?:string;kind?:string;description:string;executable:string;args:string[];command:string;timeout_seconds:number;risk?:string;risk_reason?:string;may_access_network?:boolean }[];
}
export interface TerminalTask {
  conversation_id?:string|null;
  result?: {schema_version:number;stage:string;planning:string;execution:string;verification:string;outcome:string;message:string;interpretation?:string|null;completed_steps:number;planned_steps:number};
  task_id:string;instruction:string;status:string;model?:string;relative_dir?:string;
  plan?:TerminalPlan|null;plan_hash?:string|null;expires_at?:string|null;confirmed_at?:string|null;
  error?:string|null;summary?:string;digest?:string|null;created_at:string;
  steps?:{step_index:number;status:string;stdout:string;stderr:string;exit_code:number|null;error?:string|null;facts?:PortFacts|null}[];
}

export interface TerminalConversationSummary {
  conversation_id:string;title:string;task_count:number;created_at:string;updated_at:string;
}

export interface TerminalConversation {
  conversation_id:string;turns:number;raw_turns:number;used_bytes:number;system_bytes:number;
  history_bytes:number;raw_history_bytes:number;budget_bytes:number;remaining_bytes:number;percent:number;
}

export interface DocumentPreview {
  document: DocumentMeta;
  segments: DocumentSegment[];
  chunks: DocumentChunk[];
  offset: number;
  limit: number;
  chunk_total: number;
}
export interface DocumentChunkWindow {
  document: DocumentMeta;
  segment?: DocumentSegment | null;
  segments: DocumentSegment[];
  chunks: DocumentChunk[];
  chunk_total: number;
  target_chunk_id: string;
}
