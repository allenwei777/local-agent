# Architecture

local-agent is a single-user, local-first Web workbench. Current runtime paths
are described here; some scaffold interfaces remain reserved, not production
features. The application is not a multi-tenant service or a security sandbox.

## Runtime layers

- React/TypeScript/Vite + Ant Design: single navigation/history sidebar and pages for
  chat, knowledge-base file management/preview, experimental material precheck with
  nested rule authoring, terminal, browser reader, project memory, background jobs and
  execution history; chat supports Markdown/math/code rendering and vision images.
- FastAPI: loopback API, SSE chat, packaged static Web UI and local admin-independent jobs.
- [Chat provider settings](chat-providers.md) persist locally and support explicit connection checks.
  The main SQLite database holds non-secret profiles in `chat_providers`. Bearer
  keys can come from an explicit UI write, the user's launch environment, or
  the system credential store on macOS and Windows. The settings page can fetch
  the model list or send a fixed text test with a 64-token output budget. The chat page can select an
  external model explicitly. Its SSE route sends the current text by default and can
  include bounded completed turns when authorized. Conversations bind the provider
  and revision, while individual turns record the model.
- `ollama_client.py`: installed-model validation, streaming chat with optional thinking
  levels, structured tool decisions and dense embedding calls to local Ollama only.
- `knowledge.py` + `ingest/chunker.py`: upload validation for text/code/structured/Office/PDF
  text formats (PDF/Office text only, no OCR), heading/fence-aware chunking, serial indexing,
  status, hybrid retrieval and auto-mode probe filtering.
- `agent/toolbox.py` + `agent/executor.py`: registered read-only tools, argument checks,
  bounded model/tool/observation loop and source labeling; optional diagnostics
  (`check_port`/`system_info`) require per-task opt-in.
- `jobs.py`: lifespan-owned worker, model-lock scheduling and task lifecycle.
- `precheck_domains.py` defines material domain packs (activity registration, invoice) for fields, events, scopes, rule kinds and formats; `precheck_contract.py`, `precheck_rule_service.py`, `precheck_material_service.py`,
  `precheck_engine.py`, `precheck_review_service.py`: Aim 3 versioned rule sets, material
  extraction, deterministic evaluation and dual-evidence review tasks.
- `precheck_rule_authoring*.py`: conversational rule authoring under material precheck;
  drafts stay editable in `precheck-rule-authoring.db`, while explicit confirmation
  publishes immutable versions into `precheck-rules.db` with a publication origin record.
- Legacy `precheck.py` / `precheck_workflow.py` / `rule_studio*.py` remain behind
  collapsed research areas and legacy API tests; they are not the current precheck UI.
- `store/`: SQLite business records (documents/chunks/FTS5, conversations/messages,
  images, runs/events, jobs, projects/memories), rebuildable LanceDB vector index,
  and separate precheck, material, rule-set and rule-authoring databases.

## Optional browser reader

MV3 extension opens only an explicitly requested new tab in its installed browser profile.
A local page generates a short-lived one-time pairing code; extension-origin bound bearer tokens
permit only the browser bridge routes. One-time setup is persistent: SQLite stores extension origin
and a token hash only; trusted extension storage keeps its own connection credential. MV3 background
WebSocket with heartbeats/reconnect runs without a control page. Revocation invalidates credentials;
service restart retains setup, never replays lost jobs. Host access requires user-granted optional permission;
fixed ISOLATED extraction captures visible main-document text/labels, never cookies/storage/input
values. Browser records expire in memory, separate from SQLite/RAG/chat. Analysis is explicit,
bounded, local and tool-free; page data is untrusted. No click/submit/header mutation in this phase.
See [implementation and acceptance](browser-reader-implementation.md); actual logged-in extension
navigation is not certified until user installs and validates it.

## RAG data flow

1. Text/code/structured/Office/PDF-text upload (32 MB default limit; the UI imports files
   independently, `/api/documents/batch` can still merge) → local random-ID file and SQLite
   document record; unsupported/empty/oversized files are rejected with clear errors.
2. Heading/fence-aware chunks → local dense embeddings → LanceDB index.
3. Query → cosine vector candidates + SQLite FTS5 English terms/Chinese bigrams.
4. RRF fusion and ready-document filtering → bounded evidence context.
5. Auto mode (`mode=auto`) may probe ready documents when the initial route is plain chat:
   keep semantic hits within cosine distance ≤ 0.45, fuse with FTS5, switch to `knowledge`
   with citations on a hit, or fall back to `chat` on no evidence (explicit modes bypass it).
6. Local model answer → persisted labeled citations and links to source chunks.

SQLite is the document/chunk/status authority. LanceDB is a rebuildable vector
copy, not a second independent business database. Top-K evidence retrieval does
not guarantee full-document summarization or exhaustive cross-document review.

## Agent execution

The current executor uses local Ollama tool decisions rather than a separate
implemented planning service. Tools include imported-knowledge search/read and
bounded arithmetic. Per-task opt-in adds `check_port` and `system_info` only.
Successful actual tool calls satisfy explicit required-tool conditions; errors
or a model's verbal claim of action do not. Tool outputs/document content are
untrusted evidence, not permission grants. Sources, steps and final results are
recorded locally. Step/tool/time/input budgets and cancellation bound execution.

`agent/planner.py`, `agent/memory.py`, older `rag/`/pipeline abstractions and
`interfaces.py` include scaffold/reserved code; their existence is not evidence
of layered memory, separate planning, production ACLs or zero-cost backend swaps.
Current code still depends directly on SQLite repositories and Ollama settings
in places. Stronger interface boundaries require a future refactoring module.

## Background jobs

Web submission → `POST /api/jobs` (202) → SQLite jobs → lifespan worker → shared
chat-model lock → Agent loop → persisted results/events → Web two-second polling.
The worker is not owned by an HTTP/SSE request. Leaving the page stops polling,
not execution. Jobs waiting for the model lock remain queued. Queued cancellation
is immediate; running cancellation stops its child task and records a terminal
state even when cancellation arrives before the child's first scheduled step.

On startup queued jobs resume and abandoned running/cancelling jobs become
interrupted. Explicit retry creates a new linked job; no blind replay. The
computer and backend process must remain running: there is no login item,
system daemon, distributed queue or high-availability deployment. Run only one
backend worker/instance per database. See [background-jobs-design.md](background-jobs-design.md).

## Confirmed AI terminal V3

New tasks use `terminal/plans.py`: the model generates actual exec program/arguments
or a full shell script, not a functional action enum. The backend resolves programs,
binds directory/executable identity and exact content to an immutable plan hash. Scripts
run via a fixed bash launcher with no initialization files and pipefail; exec avoids shell.

Observation requests without detected modifying effects can auto-run and record that decision;
other plans require explicit current-account/no-sandbox acknowledgement. Effect detection is
heuristic, not a proof that arbitrary executables cannot mutate state. The console's
`y` answer is one explicit confirmation carrying the account/high-risk/network records
for the plan shown on screen; potential code/file effects and network access are listed
before it is accepted. Warnings are heuristic, not an isolation boundary: arbitrary
commands can access the user's files/network beyond their initial cwd. No sudo/password
or interactive PTY is provided.
Each step is bounded to 300 seconds/128KiB; process-group cleanup, cancel and restart records
remain. Failed commands are not repaired/rerun without a new plan and confirmation.

`GET /api/terminal/transcript` returns recent tasks in chronological order for the
single console scrollback; the page no longer needs a separate list/detail selection.
Planning prepends a bounded summary (≤6 finished exchanges: request, commands, exit codes,
truncated output) marked as untrusted data so follow-ups have context; it cannot reuse
an earlier approval or inject instructions. Free text in the input box is always planned
by the model, never executed as a literal shell line.

Legacy catalog records remain readable; new plans never depend on those action enums.
Recognized exact local lsof results retain structured port facts. Sysctl physical-memory
output has deterministic GiB/GB formatting; other summaries remain model interpretations.
See [generative-terminal-design.md](generative-terminal-design.md).

## Chat context and answer reliability

`chat_context.py` budgets UTF-8 bytes conservatively, reserves output and safety overhead,
and removes oldest complete exchanges from model input while SQLite keeps full history.
The context endpoint exposes used/remaining and included/total turns; it is not exact tokenizer accounting.
Deep mode uses bounded Ollama thinking except full-match decimal comparison and ASCII letter
count questions in plain chat, which use `answer_review.exact_answer`. The draft-review function
is experimental and is not called by production chat routes: local tests showed regressions.
Agent mode does not accept deep mode. See [reasoning-reliability.md](reasoning-reliability.md).

## Unified terminal result

`terminal/results.py` produces the same `result` for detail/transcript/UI from persisted plan,
step status and terminal outcome. Planning, execution and verification are distinct fields;
`message` is factual while `interpretation` is model prose. Completed generic commands do not
imply a verified business goal. Terminal tasks persist `outcome`; legacy rows remain conservatively
unverified without rewriting history. Known TCP observations and post-termination checks record
verification passed/failed. See [quality report](quality-acceptance-report.md).

## SQLite records

- `terminal_conversations` / `terminal_tasks` / `terminal_steps`: terminal titles, plans,
  approvals and actual outputs. Rename changes title only; delete refuses active tasks and
  otherwise removes the conversation's task/step records.
- `documents` / `chunks` / FTS5: uploaded metadata, chunk text and keyword index.
- `conversations` / `messages`: history, reply state, source citations and optional images.
- `images` / local image files: vision upload metadata and per-message attachments.
- `runs` / `run_events`: durable model/tool action records.
- `jobs`: instructions, diagnostic scope, status, timestamps, result, error and
  related conversation/run/retry parent. Linked conversations cannot be deleted
  via the ordinary chat endpoint. Task deletion is not implemented.
- Projects and long-term memory (`projects`/`memories`): explicit boundaries, human
  confirmation and version replacement; model-extracted candidates require confirmation.
- `precheck-rules.db`, `precheck-materials.db`, `precheck-reviews.db` and
  `precheck-rule-authoring.db`: frozen rule-set versions and origins, extracted material
  blocks, review tasks/confirmations, and editable rule-authoring sessions/drafts/messages,
  separate from the main conversation store. `precheck-workflows.db` and `rule-studio.db`
  remain legacy experimental stores.

## Offline and capability boundary

Dependencies and weights are downloaded separately while online. The Ollama client
uses loopback and ignores environment proxies. The local chat validator rejects
cloud stubs. The configured online endpoint receives explicit model discovery,
connection tests and online chat requests. Online chat sends the current text and
may include completed turns from that conversation after separate consent. Workbench
documents, images, project memory and tool results remain local.
The UI bundles assets locally and blocks remote images in chat.
The application has no telemetry or contribution collectors.

Diagnostic adapters use public, fixed read-only code, no shell or sudo; port
lookup is limited to current-user-visible TCP listeners. Machine results and
private imported documents stay in ignored local data, never repository fixtures.
The confirmed terminal is the exception to read-only job tools: it can execute reviewed
commands/scripts, modify files and access network if authorized. No GUI/browser automation,
tenant authentication/isolation or enterprise compliance certification is provided. Basic
Host/Origin checks and risk confirmations are not OS/file/network isolation.
