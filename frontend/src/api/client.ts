import type { Conversation, DocumentChunkWindow, DocumentMeta, DocumentPreview, ModelList, SavedMessage, Job, TerminalTask } from "./types";

export async function responseError(res: Response): Promise<string> {
  try {
    const body = await res.json();
    return typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`;
  } catch { return `Request failed (${res.status})`; }
}
async function parseJson<T>(res: Response): Promise<T> {
  if (!res.ok) throw new Error(await responseError(res));
  return res.json() as Promise<T>;
}
export async function listJobs(offset=0): Promise<{jobs:Job[]}> {
  return parseJson(await fetch(`/api/jobs?limit=50&offset=${offset}`));
}
export async function getJob(id:string): Promise<Job> {
  return parseJson(await fetch(`/api/jobs/${encodeURIComponent(id)}`));
}
export async function submitJob(instruction:string,model:string,allow_diagnostics:boolean): Promise<Job> {
  return parseJson(await fetch('/api/jobs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({instruction,model,allow_diagnostics})}));
}
export async function cancelJob(id:string): Promise<Job> {
  return parseJson(await fetch(`/api/jobs/${encodeURIComponent(id)}/cancel`,{method:'POST'}));
}
export async function retryJob(id:string): Promise<Job> {
  return parseJson(await fetch(`/api/jobs/${encodeURIComponent(id)}/retry`,{method:'POST'}));
}

export async function terminalCapabilities(): Promise<{workspace:string;scope:string;actions:{action:string;description:string}[]}> {
  return parseJson(await fetch('/api/terminal/capabilities'));
}
export async function listTerminal(offset=0): Promise<{tasks:TerminalTask[]}> {
  return parseJson(await fetch(`/api/terminal?limit=50&offset=${offset}`));
}
export async function terminalTranscript(limit=30,conversation_id?:string): Promise<{tasks:TerminalTask[]}> {
  const q=new URLSearchParams({limit:String(limit)});
  if(conversation_id)q.set('conversation_id',conversation_id);
  return parseJson(await fetch(`/api/terminal/transcript?${q.toString()}`));
}
export async function listTerminalConversations(): Promise<{conversations:import('./types').TerminalConversationSummary[]}> {
  return parseJson(await fetch('/api/terminal/conversations'));
}
export async function terminalConversation(conversation_id?:string): Promise<import('./types').TerminalConversation> {
  const q=conversation_id?`?conversation_id=${encodeURIComponent(conversation_id)}`:'';
  return parseJson(await fetch(`/api/terminal/conversation${q}`));
}
export async function newTerminalConversation(): Promise<import('./types').TerminalConversation> {
  return parseJson(await fetch('/api/terminal/conversation',{method:'POST'}));
}
export async function renameTerminalConversation(id:string,title:string): Promise<void> {
  await parseJson(await fetch(`/api/terminal/conversations/${encodeURIComponent(id)}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({title})}));
}
export async function deleteTerminalConversation(id:string): Promise<void> {
  await parseJson(await fetch(`/api/terminal/conversations/${encodeURIComponent(id)}`,{method:'DELETE'}));
}
export async function getTerminal(id:string): Promise<TerminalTask> {
  return parseJson(await fetch(`/api/terminal/${encodeURIComponent(id)}`));
}
export async function proposeTerminal(instruction:string,model:string,relative_dir:string,conversation_id?:string): Promise<TerminalTask> {
  return parseJson(await fetch('/api/terminal',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({instruction,model,relative_dir,conversation_id})}));
}
export async function confirmTerminal(id:string,plan_hash:string,approval?:import('./types').TerminalApproval): Promise<TerminalTask> {
  return parseJson(await fetch(`/api/terminal/${encodeURIComponent(id)}/confirm`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({plan_hash,...approval})}));
}
export async function cancelTerminal(id:string): Promise<TerminalTask> {
  return parseJson(await fetch(`/api/terminal/${encodeURIComponent(id)}/cancel`,{method:'POST'}));
}

export async function getModels(): Promise<ModelList> {
  return parseJson(await fetch("/api/models"));
}
export async function listChats(): Promise<{ conversations: Conversation[] }> {
  return parseJson(await fetch("/api/chats"));
}
export async function getChat(id: string): Promise<{ conversation: Conversation; messages: SavedMessage[] }> {
  return parseJson(await fetch(`/api/chats/${encodeURIComponent(id)}`));
}
export async function renameChat(id: string,title: string): Promise<void> {
  await parseJson(await fetch(`/api/chats/${encodeURIComponent(id)}`,{method:"PATCH",headers:{"Content-Type":"application/json"},body:JSON.stringify({title})}));
}
export async function memoryApi(path:string,method='GET',body?:unknown) {
  return parseJson<any>(await fetch('/api/memory/'+path,{method,headers:{'Content-Type':'application/json'},...(body===undefined?{}:{body:JSON.stringify(body)})}));
}
export async function deleteChat(id: string,deleteMemories=false): Promise<void> {
  await parseJson(await fetch(`/api/chats/${encodeURIComponent(id)}${deleteMemories?'?delete_memories=true':''}`, { method: "DELETE" }));
}
export async function listDocuments(): Promise<{ documents: DocumentMeta[] }> {
  return parseJson(await fetch("/api/documents"));
}
export async function uploadImage(file: File): Promise<import('./types').UploadedImage> {
  const form = new FormData();
  form.append("file", file);
  return parseJson(await fetch("/api/images", { method: "POST", body: form }));
}
export async function uploadDocument(file: File): Promise<DocumentMeta> {
  const form = new FormData();
  form.append("file", file);
  return parseJson(await fetch("/api/documents", { method: "POST", body: form }));
}
export async function uploadDocuments(
  files: File[],
  options: { merge?: boolean; title?: string; segment_pattern?: string } = {},
): Promise<{ documents: DocumentMeta[] }> {
  const form = new FormData();
  for (const file of files) form.append("files", file);
  form.append("merge", String(options.merge ?? true));
  if (options.title) form.append("title", options.title);
  if (options.segment_pattern) form.append("segment_pattern", options.segment_pattern);
  return parseJson(await fetch("/api/documents/batch", { method: "POST", body: form }));
}
export async function getDocument(id: string, offset = 0, limit = 20): Promise<DocumentPreview> {
  const query = new URLSearchParams({ offset: String(offset), limit: String(limit) });
  return parseJson(await fetch(`/api/documents/${encodeURIComponent(id)}?${query}`));
}
export async function getDocumentChunk(id: string, chunkId: string): Promise<DocumentChunkWindow> {
  return parseJson(await fetch(`/api/documents/${encodeURIComponent(id)}/chunks/${encodeURIComponent(chunkId)}`));
}
export async function renameDocument(id: string, title: string): Promise<void> {
  await parseJson(await fetch(`/api/documents/${encodeURIComponent(id)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title }),
  }));
}

export async function reindexDocument(id: string): Promise<void> {
  await parseJson(await fetch(`/api/documents/${encodeURIComponent(id)}/reindex`, { method: "POST" }));
}
export async function deleteDocument(id: string): Promise<void> {
  await parseJson(await fetch(`/api/documents/${encodeURIComponent(id)}`, { method: "DELETE" }));
}
