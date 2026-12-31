"""Shared Pydantic models for API requests/responses and internal records."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    # Optional tool-call metadata, populated by the agent layer.
    tool_calls: list[dict] | None = None
    # Base64 image payloads for vision models (Ollama message.images).
    images: list[str] | None = None
    # Stored image attachment ids; never serialized into model payloads.
    image_ids: list[str] | None = Field(default=None, exclude=True)


class Citation(BaseModel):
    document_id: str
    document_title: str
    chunk_id: str
    heading: str | None = None
    snippet: str


class RetrievedChunk(BaseModel):
    chunk_id: str
    document_id: str
    document_title: str
    heading: str | None = None
    text: str
    score: float = 0.0


class DocumentMeta(BaseModel):
    document_id: str
    title: str
    source_path: str | None = None
    chunk_count: int = 0
    # Reserved for future multi-tenant / ACL support. Local build treats as public.
    owner_id: str | None = None
    tenant_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ChatRequest(BaseModel):
    # Never silently interpret an external provider selection as a local chat.
    provider_id: Literal["ollama"] = "ollama"
    message: str = Field(min_length=1, max_length=20000)
    conversation_id: str | None = None
    project_id: str | None = Field(default=None,max_length=64)
    use_memory: bool = True
    exclude_memory_ids: list[str] = Field(default_factory=list,max_length=100)
    reasoning: bool = False
    reasoning_effort: Literal["off", "low", "high", "xhigh"] | None = None
    max_output_tokens: int | None = Field(default=None, ge=128, le=65536)
    top_p: float | None = Field(default=None, ge=0, le=1)
    sampling_top_k: int | None = Field(default=None, ge=1, le=500)
    repeat_penalty: float | None = Field(default=None, ge=0.5, le=2)
    seed: int | None = Field(default=None, ge=0)
    use_knowledge_base: bool = False
    mode: Literal["auto", "chat", "knowledge", "agent"] = "auto"
    temperature: float | None = Field(default=None,ge=0,le=2)
    model: str | None = Field(default=None, max_length=200)
    top_k: int | None = Field(default=None, ge=1, le=20)
    # Exact attachment scope for this conversation. None keeps the current
    # scope; an empty list clears it and falls back to all indexed documents.
    document_ids: list[str] | None = Field(default=None, max_length=500)
    image_ids: list[str] | None = Field(default=None, max_length=6)


class ChatStreamEvent(BaseModel):
    type: Literal["meta", "thinking", "token", "citation", "step", "done", "error"]
    run_id: str | None = None
    event: dict | None = None
    conversation_id: str | None = None
    message_id: int | None = None
    memory_ids: list[str] | None = None
    memory_bytes: int | None = None
    model: str | None = None
    mode: Literal["chat", "knowledge", "agent"] | None = None
    content: str | None = None
    citations: list[Citation] | None = None
    error: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
