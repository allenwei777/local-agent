<div align="center">

<img src="docs/assets/wordmark.svg" width="390" alt="local-agent" />

<p><strong>A local-first, open-source agent workbench that runs without cloud APIs at runtime</strong></p>

<p>Chat · Markdown knowledge bases · Sourced answers · Controlled tool execution<br />All running on your own computer.</p>

<p>
  <a href="https://github.com/allenwei777/local-agent/actions/workflows/ci.yml"><img src="https://github.com/allenwei777/local-agent/actions/workflows/ci.yml/badge.svg" height="22" alt="CI" /></a>
  <a href="https://github.com/allenwei777/local-agent/releases/latest"><img src="https://img.shields.io/github/v/release/allenwei777/local-agent?include_prereleases&amp;label=release" height="22" alt="Latest release" /></a>
  <img src="docs/assets/badge-alpha.svg" height="22" alt="Developer Alpha" />
  <img src="docs/assets/badge-license.svg" height="22" alt="MIT License" />
  <img src="docs/assets/badge-local.svg" height="22" alt="Local-first" />
</p>

<p>
  <a href="#quick-start"><kbd>Quick start</kbd></a>
  &nbsp;
  <a href="#capabilities"><kbd>Capabilities</kbd></a>
  &nbsp;
  <a href="#architecture"><kbd>Architecture</kbd></a>
  &nbsp;
  <a href="https://allenwei777.github.io/local-agent/"><kbd>Website</kbd></a>
  &nbsp;
  <a href="README.md"><kbd>中文</kbd></a>
  &nbsp;
  <a href="README.html"><kbd>HTML edition</kbd></a>
</p>

</div>

> **Developer Alpha**: the current focus is local chat, document knowledge bases, and traceable citations.
> The AI terminal, browser reader, material precheck, and rule authoring are experimental; existing tests do not mean every
> natural-language command is reliable or safe. See the [Alpha→Beta quality plan](docs/alpha-beta-quality.md)
> for release gates.

## Preview

<p align="center">
  <img src="docs/assets/preview-home-en.png" width="720" alt="local-agent new chat home in English: scenario presets, auto routing and local model" />
</p>

<p align="center">New chat home: quick Q&amp;A / document Q&amp;A / vision Q&amp;A / code assistant / deep analysis / calculator; local runtime with automatic document-retrieval and tool routing.</p>

## Why

Chat and knowledge retrieval run locally.
Answers include citations that jump back to the source, and execution records are kept separate from
model explanations. There is no telemetry or contribution-rate collection.

[Provider settings](docs/chat-providers.md) support personal keys for SiliconFlow or a custom compatible endpoint. Keys entered in the UI last for the process lifetime by default. On macOS and Windows you can opt in to local system credential storage and restore them on restart. The backend also accepts credentials injected at startup. Chat defaults to Ollama. Online chat sends the current text turn by default. Switch models within the same provider and opt in to include recent completed turns. Users can also request model discovery or a connection check with the fixed text `Reply OK`.

The first release is a single-user, single-machine developer product, not a multi-user production service.

## Capabilities

| Module | Capability | Status |
| --- | --- | --- |
| Chat | Local models, streaming answers (including thinking), stop generation, SQLite restore; vision models accept image Q&A (PNG/JPEG/WebP, ≤8 MB each, up to 6 per message) | Available |
| Knowledge base | Markdown/TXT/JSON/JSONL/CSV/TSV/YAML/XML/HTML/common code/XLSX/DOCX/PPTX/PDF upload (32 MB per file by default; the UI imports multiple files independently while `/api/documents/batch` merge remains available; PDF/Office extract text only, no OCR), structure-aware chunking, resumable indexing, search, rename, reindex, delete, source/chunk preview and citation jump-back | Available |
| Citation Q&A | LanceDB vectors + SQLite FTS5 Chinese bigram recall, RRF fusion; citations persist with history | Available |
| Auto routing | Default `auto` mode picks chat / knowledge Q&A / read-only tools by deterministic intent cues without an extra model call. When a text question lands in chat while ready documents exist and no image is attached, it runs one local semantic probe (LanceDB cosine distance ≤ 0.45): hits switch to knowledge Q&A with citations, misses fall back to chat; API callers can still pass an explicit mode | Available |
| Project memory | Project boundaries, human confirmation, version replacement, up to 6 recalled items | Available |
| Agent | Knowledge search, document reading, controlled arithmetic; persisted tool events | Available |
| Task center | Durable queue, cancellation, explicit retry, restart recovery | Available |
| Experience | Model picker (thinking effort/output limit/presets/sampling), question outline, context usage, Markdown export, math/table/code rendering, draggable sidebar width | Available |
| AI terminal | Natural-language command generation, side-effect checks, `y`/`n` approval, session transcript | Experimental |
| Browser reader | Read-only extension, one-time pairing, background reconnect, per-site permission | Experimental |
| Material precheck | Frozen rule-set versions, multi-file material blocks, four-step tasks, dual-evidence drafts, confirmation, cancel/retry/archive/cleanup | Experimental |
| Rule authoring | Material-precheck submodule: natural-language clarification, rule-set drafts, editing, explicit publication and frozen versions | Experimental |

## Quick start

Prerequisites: Python 3.11–3.14, Node 22 (at least 22.12) or 24 LTS, and official Ollama.
After downloading dependencies and weights, local chat works offline.

**1. Install**

```bash
git clone https://github.com/allenwei777/local-agent.git
cd local-agent
cp .env.example .env
bash scripts/setup.sh
```

**2. Start the model service**

```bash
# Terminal 1: local only, cloud disabled
bash scripts/ollama.sh serve
```

**3. Download models and start the workbench**

```bash
# Terminal 2: download on first run; skip if already present
bash scripts/ollama.sh pull qwen3:14b
bash scripts/ollama.sh pull bge-m3
bash scripts/start.sh
```

Open **http://127.0.0.1:8000/**. The default model comes from `.env` (sample: `qwen3:14b`); the work mode is chosen automatically per turn (chat / document retrieval / read-only tools), and the model picker switches models and adjusts thinking effort and output limit. Image Q&A requires switching to an installed local model marked as vision.

First run:

1. Import `examples/sample-knowledge.md` and ask “what are the design principles in this document?” — it auto-routes to knowledge Q&A with citations.
2. Ask “compute (73*4)+8/2” — it auto-routes to Agent tools; expand the execution record to inspect the call.
3. Open **Material Precheck · Experimental** → **Rule authoring**, describe the precheck requirements in natural language and publish a confirmed rule set; return to **Material precheck** and upload material.

> Chat and task-center tools are read-only; use the separately confirmed AI terminal when you need a shell.

## Architecture

| Layer | Implementation |
| --- | --- |
| Web | React / TypeScript / Vite / Ant Design |
| API | FastAPI / Pydantic / HTTPX |
| Inference | Local Ollama chat and embeddings; model capabilities (vision/tools/thinking) come from the installed model |
| Document parsing | Local text extraction for text/code/structured files and XLSX/DOCX/PPTX/PDF (text only, no OCR) |
| Business data | SQLite: conversations, image metadata, documents, chunks, task queue, run events, projects and memory; precheck, rule authoring, materials and frozen rule sets use separate SQLite files |
| Retrieval copy | LanceDB dense vectors + SQLite FTS5 |

## Tech stack

| Layer | Choice |
| --- | --- |
| Inference model | Qwen4-35B-A3B (MoE, 35B total / ~3B active per token, native multimodal and four thinking levels); NVFP4 quantized: ~35GB on disk, 23.6GB resident; lightweight fallback `qwen3:14b` |
| Local inference | Ollama 0.40.25 + Apple MLX/Metal, 100% GPU offload; xgrammar structured output / function calling; 128K context, KV cache `q8_0`, streaming PLE, MTP speculative decoding |
| Embeddings & retrieval | `bge-m3` embeddings + LanceDB vectors + SQLite FTS5 Chinese bigrams with RRF fusion |
| Backend | Python FastAPI + Uvicorn (127.0.0.1:8000), SSE events meta / thinking / token / citation / done |
| Frontend | React 18 + TypeScript + Vite + Ant Design |
| Data & storage | SQLite (conversations, image metadata, documents, jobs, memory, run events) plus local `data/` files; precheck, rule authoring and rule-set versions use separate SQLite files |
| Deployment safety | Loopback-only binding, cloud disabled, startup preflight (port + memory), watchdog (memory / swap / model size / LLM count), human-confirmed terminal with no sandbox |

See the [website tech-stack page](https://allenwei777.github.io/local-agent/stack.html) for the full chain
(model architecture, quantization, MLX, streaming PLE, MTP, watchdog scripts, and local measurements).
The guard scripts are reference local configuration and are not bundled in the repository.

## Deep dive

<details>
<summary><strong>Chat, auto routing and generation controls</strong> · automatic mode, vision uploads, remembered settings</summary>

New conversations default to `auto` mode: the backend first routes each turn to free chat, knowledge Q&amp;A, or read-only Agent tools using deterministic intent cues without an extra model call; an explicit `mode` is still respected, and the current route appears in the right summary pane. If a text question lands in chat while ready knowledge-base documents exist and no image is attached, the backend runs one local semantic probe with `bge-m3` + LanceDB and keeps only semantic hits with cosine distance ≤ 0.45 before RRF fusion with FTS5 results: relevant evidence switches the turn to knowledge Q&amp;A with citations, while no evidence falls back to free chat; selected citations are persisted with the message and emitted as `citation` events. The cutoff is calibrated empirically for the current `bge-m3` model and local sample set, so recalibrate it if the embedding model changes (see [Knowledge design · auto-mode knowledge probe](docs/knowledge-design.md#自动模式知识库探测)).

The model picker switches installed local models, thinking effort (off/low/high/xhigh), output limit, and presets, and exposes advanced sampling parameters; settings persist in browser `localStorage`. Models with thinking capability stream their reasoning.

Models marked as vision can receive PNG/JPEG/WebP uploads from the composer (≤8 MB each, up to 6 per message); images are stored locally in `data/images` and are not added to the knowledge base. Document attachments use the same composer entry and scope retrieval to the current conversation.

</details>

<details>
<summary><strong>Projects &amp; long-term memory</strong> · project boundary, human confirmation, versioning</summary>

The **Project Memory** page manages projects and long-term memory. A project is also the memory boundary
for new conversations: after selecting a project, new conversations bind to it; existing conversations
cannot switch projects in place.

Memories are divided into personal preferences, project rules, confirmed decisions, current progress,
and conversation summaries. Manually saved records take effect immediately; model-extracted candidates
must be confirmed by a human, and unconfirmed candidates are not recalled. During chat, only active
memories that match the current question and have not expired are recalled, up to 6 items, subject to
the context budget.

Editing the same topic creates a new version that replaces the old one; deleting a project unbinds
conversations but keeps the original conversations. Memory is not execution evidence or operation
authorization; each item is limited to about 800 bytes.

</details>

<details>
<summary><strong>Material precheck and rule authoring (experimental)</strong> · conversational rules, frozen versions, dual evidence</summary>

The **Material Precheck · Experimental** page has two submodules:

- **Rule authoring**: first choose a material domain (built in: activity registration and invoice), then describe fields, required/optional rules, constraints, formulas, exceptions and unsupported checks in natural language; the local model clarifies and drafts a rule set. You can edit the table or JSON, pass structural validation, explicitly confirm and publish an append-only frozen version.
- **Material precheck**: select a frozen rule-set version, upload up to five material files (48,000-character extraction cap per file; smaller contexts scale the cap down), then run **lookup → extract → validate → draft**. Each field shows its value, status, rule IDs/rule source lines and material citations. Missing/uncertain evidence, conflicts and undecided items block confirmation; confirmation requires checking “I have reviewed the material and rule text”.

Domain packs define available fields, scopes and rule kinds: activity registration supports applicant name, contact email, phone, age, campus/community/lecture events and student/staff scopes; invoice supports invoice number, issue date, buyer/seller names, amount, tax, tax rate and total, with `invoice_no`/`date_iso` formats, numeric ranges and `sum` formulas (e.g. total = amount + tax with tolerance). Image resolution, QR/OCR, attachment inspection and invoice authenticity remain issue-only. Tasks, materials, frozen rule sets and authoring drafts use separate SQLite files (`precheck-reviews.db`, `precheck-materials.db`, `precheck-rules.db`, `precheck-rule-authoring.db`); task management includes search, status filters, cancel, retry, archive and expiry cleanup.

> Material precheck and rule authoring remain experimental. AI only drafts rules; unpublished drafts never enter precheck, and local confirmation does not mean registration or business approval.

</details>

<details>
<summary><strong>Browser reader (optional extension · experimental)</strong> · read-only, one-time pairing</summary>

Install the [read-only extension](browser-extension/README.md) manually in a Chrome profile, pair it with
the local service, grant per-site permission, and read visible text and controls in a new tab. You can
explicitly hand the page to the local model for analysis.

Pair once; afterwards it reconnects in the background, and daily use only requires entering a URL.
Only the pairing origin/token hash is persisted; page content and analysis stay in memory only.
The current extension is 0.2; upgrading from 0.1 requires reloading the extension and completing one
pairing migration.

No clicks, submissions, request headers, cookies, or browser storage are read. Visiting a web page uses
the network; content is kept in memory for about 10 minutes and is not written to the database. Reusing
real logged-in sessions still requires post-install acceptance.

</details>

<details>
<summary><strong>Task center</strong> · durable queue, cancellation, retry</summary>

Open **Task Center** from the navigation, enter an instruction, and submit. The task is persisted
immediately in the local database and executed by an independent background worker. Refreshing,
navigating away, or closing the page does not cancel the task.

Queued/running tasks can be cancelled; failed/cancelled/interrupted tasks can be explicitly retried as a
new task while the old record is retained. Queued tasks resume after a service restart; running tasks are
marked interrupted and are never replayed automatically.

For example, enter “which process is listening on port 8091” and **first check the box to allow read-only
local diagnostics**. Diagnostics expose only TCP listener processes and basic system information, not
arbitrary commands, process termination, or desktop control.

</details>

<details>
<summary><strong>AI terminal (experimental)</strong> · generated commands, human approval, no sandbox</summary>

Open **AI Terminal** to use the same single sidebar, central content, and right summary shell as the chat
page; the main area keeps the monospace command/output feel. A fixed `❯` natural-language input sits at
the bottom, and the right outline only navigates recently loaded tasks.

Natural language input → AI generates actual commands/arguments or a complete shell script → backend
checks the plan and side effects → observation queries with no detected writes or other side effects run
automatically; other plans display their impact, and you type `y` to execute or `n` to cancel (inline
buttons work too) → background execution → stdout/stderr, exit code, and explanation are appended.

A single `y` means: allow execution with the current account, accept no OS sandbox, and accept the file
modifications/network impact listed on screen. The approval binds to the complete command (hash) and is
valid for 10 minutes; changed content must be re-generated. Cancellation only stops the process and does
not roll back file changes.

> **There is no OS sandbox or network firewall.** The initial cwd is restricted to the configured
> workspace, but commands can access files and networks available to the current account. Inference stays
> local at runtime, but approved commands may use the network — a different boundary from the model's
> cloud ban. Do not authorize untrusted projects/scripts.

The default workspace is this repository; set `TERMINAL_WORKSPACE` in the local `.env` to another trusted
project. See the [terminal console design](docs/terminal-console-design.md) and
[generative terminal design](docs/generative-terminal-design.md).

</details>

## Verification

```bash
cd backend
.venv/bin/python -m pytest -q
.venv/bin/ruff check app tests
cd ../frontend
npm test
npm run build
cd ../browser-extension
npm test
cd ..
backend/.venv/bin/ruff check --config backend/pyproject.toml scripts
```

Additional real local tests: `scripts/smoke-local.py`; mock tests are not real inference.
Repository source check: `python scripts/check-public.py`; it is an auxiliary check, not a complete secret scan.

## Boundaries

- The first release does not support OCR/scanned-document recognition, web search, enterprise connectors, or multi-user login, and does not claim to fit hundreds of thousands of characters into one context. PDF/DOCX/PPTX/XLSX extraction is text-only and ignores embedded images or charts; image Q&A requires a local model marked as vision.
- Long-document batch 1 supports 32 MB import, paginated preview, conversation-scoped retrieval, and resumable indexing; hierarchical summaries and whole-book Q&A are not implemented.
- Agent tools are read-only; the AI terminal can execute commands after human confirmation and access files and networks available to the current account, with no OS sandbox.
- Material precheck remains experimental: AI only drafts rules and extracts material facts; rules require human publication, and precheck does not verify document authenticity or support image resolution/OCR.
- Image attachments and model output are not knowledge-base evidence.
- Single backend worker, no enterprise auth/audit/high availability, not exposed to the public internet; physical network isolation, long-running stress, and full security audits are not certified.

## Docs

| Document | Content | Type |
| --- | --- | --- |
| [Product plan](docs/product-plan.md) | Positioning, delivery boundaries, module order | Design |
| [Knowledge base](docs/knowledge-design.md) | Import, chunking, hybrid retrieval, auto-mode probe and citations | Design |
| [Long documents](docs/long-document-design.md) | 32 MB import, pagination, conversation scope; summaries not implemented | Design |
| [Agent](docs/agent-design.md) | Tool registry, loop, budgets, events | Design |
| [Browser reader](docs/browser-reader-implementation.md) | Extension pairing, read boundaries, acceptance | Implementation / acceptance |
| [Background jobs](docs/background-jobs-design.md) | Queue, worker, cancellation, retry | Design |
| [Terminal](docs/terminal-console-design.md) / [Generative terminal](docs/generative-terminal-design.md) | Session console and command generation | Design |
| [Setup](docs/setup.md) | Environment, models, data, ports | Guide |
| [Acceptance](docs/product-acceptance.md) | Automated tests, real inference, browser acceptance | Acceptance |

More: [documentation navigation](docs/README.md), [evolution history](docs/evolution.md),
[problem & decision log](docs/problem-log.md).

## Open source

Source is [MIT](LICENSE); model licenses are in [models.md](docs/models.md) and direct dependency
licenses are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Weights, private materials, `.env`,
runtime databases, and caches are not committed. Contribution rules are in
[CONTRIBUTING.md](CONTRIBUTING.md).
