# Setup (local Agent workbench)

## Prerequisites

- Python 3.11–3.14. CI runs the backend matrix on 3.11 / 3.12 / 3.14; local setup and
  tests were validated on 3.14.
- Node **22 (at least 22.12) or 24 LTS** (Vite 8 and Vitest 5), npm.
- Ollama installed separately and running locally. Only installed local chat
  models are accepted; cloud stubs and embedding-only models are blocked.

## Start

```bash
git clone https://github.com/allenwei777/local-agent.git
cd local-agent
cp .env.example .env
bash scripts/setup.sh
# In a separate terminal, if Ollama is not already running:
bash scripts/ollama.sh serve
# Download a chat model while online, before offline use:
# bash scripts/ollama.sh pull qwen3:14b
# After downloading models, use one-command packaged local start:
bash scripts/start.sh
```

Open **http://127.0.0.1:8000** (or configured BACKEND_PORT).
Select an installed chat model, send a message, stop generation, open a saved
conversation or create a new one. Changing models applies to the next message.
Model selection verifies capabilities before any message is sent to Ollama.
No weights are downloaded by `setup.sh`, the app or its model-list endpoint.

The embedding model is required for knowledge indexing/search, but not free chat.
Download `bge-m3` using `bash scripts/ollama.sh pull bge-m3`. Supported uploads are
Markdown / TXT / JSON / JSONL / CSV / TSV / YAML / XML / HTML / common code / XLSX /
DOCX / PPTX / PDF (PDF/Office extract text only, no OCR; 32 MB per file by default);
they return pending/indexing/ready/error status and failures can be reindexed. The
knowledge page imports multiple files independently (it also supports search, rename,
reindex, delete and source/chunk preview; `/api/documents/batch` merge remains available
through the API). Agent mode exposes imported knowledge reading/search, bounded arithmetic
and, only with per-task opt-in, read-only `check_port`/`system_info` diagnostics. Auto
mode also probes ready documents with a semantic distance cutoff; see
[知识库设计](knowledge-design.md#自动模式知识库探测). Model steps and tool
results are stored and can be reopened from a message.

## Background tasks

Open **/jobs** from the task-center navigation. Submit an instruction and select
an installed local model. The backend accepts it immediately, persists it in
SQLite and executes it independently of the submitting request. The page polls
status/results every two seconds; refresh, navigation and closing the page do
not cancel jobs. Cancel queued/running work explicitly. Retry creates a new job
only for failed/cancelled/interrupted work and preserves the old record.

Local diagnostics are disabled by default. To ask which process listens on a
TCP port, explicitly check the per-task diagnostic box. This exposes only
`check_port` and `system_info`; macOS/Linux port lookup requires `lsof`. No sudo,
arbitrary commands, process termination, GUI control or file write is exposed.
A lookup error is not proof that a port is free. Tool facts remain in collapsed
execution details, separately from the model answer; knowledge citations link
back to imported documents.

Keep the computer awake and backend process running. No system service or login
item is installed. On service restart queued jobs resume; active jobs become
interrupted and are never replayed automatically. Run one backend worker only.
Up to 32 pending/active jobs, 2,000-character instructions and 180 seconds per
execution are supported, within the Agent's six-step/eight-tool/120-second loop.

## Confirmed AI terminal V3

Open **/terminal**: a macOS-style terminal window. The upper pane is one continuous
scrollback of requests, generated commands, output and explanations; the bottom `❯`
input box is the conversation.

Type the task and press Enter → the AI generates real commands → review the command,
directory and warnings → type `y` (or click "执行 (y)") to approve, `n` to cancel.
`↑`/`↓` browse your local input history. While a plan awaits confirmation, other text
is rejected with a hint instead of silently discarding the plan. Confirmations stay
bound to the exact plan; a changed plan requires a new `y`. Recent transcript entries
are passed to the planner as untrusted context so follow-ups like "再看看可用内存"
work, but old approvals are never reused.

New plans are model-generated exec or shell steps, not a fixed action enum. System
queries, project tests/builds/file operations or installation can be planned; success
depends on local programs and model correctness. Missing executables are not auto-installed.

Every plan needs no-sandbox/account acknowledgement; typing `y` accepts that plus the
high-risk (code/file) and network lines shown on screen in one explicit action. A single
`y` is an explicit approval of what is displayed, not a blanket permission. Shell/unknown
code or file effects and possibly-networked operations are never hidden; the prompt lists
them before you answer. These acknowledgements are NOT an OS sandbox or firewall. Commands can access the current
user's files/network beyond initial cwd. Do not authorize untrusted projects/scripts.
Inference stays local, but an approved command may network. HOME/TMPDIR and public PATH
are supplied; the entire environment/proxy/secrets are not copied.

Exec uses resolved program+argv; shell uses fixed bash without init files and with pipefail.
At most four steps, up to 300 seconds each and 128KiB combined output per step. stdin is
closed: no password, sudo, PTY or resident service management. Failure stops later steps;
newly proposed repairs require a new confirmation. Cancel stops the launched group, not
rollback. Approved tasks survive navigation; service interruption never blindly replays.

Plans expire after ten minutes and exact content/hash acknowledgements are persisted.
Legacy results remain visible, but new tasks always use V3; replan old rejected requests.
Default workspace is this repository; configure `TERMINAL_WORKSPACE` in ignored `.env`
for another trusted project and restart. This restricts only initial cwd, not file access.
Original stdout/stderr/exit code remain authoritative. Recognized exact lsof TCP queries
use structured listener facts; sysctl physical RAM has deterministic GiB/GB formatting.
Other model summaries can still be inaccurate. Runtime records never belong in Git/issues.

## Configuration and data

The backend reads the repository-root `.env`, regardless of its working directory.
Relative data paths resolve against the repository root. Defaults bind to
loopback only. The frontend development proxy reads `BACKEND_PORT` and
`FRONTEND_PORT` from that same configuration file; no server secrets are exposed
as frontend environment variables.

`NUM_CTX` reserves `NUM_PREDICT` tokens for output. Input budgeting conservatively
uses UTF-8 bytes plus overhead, not an exact model tokenizer. Older completed
turns are omitted as pairs when they exceed the budget. Oversized new messages
are rejected. The model's actual native context limit must be checked separately.

SQLite stores messages and generation states: complete / generating / error /
interrupted. Abandoned generations become interrupted on startup. Cancellation
stores partial output; failed/interrupted turns do not enter future prompts.
The API accepts only **one generation at a time**; run **one backend worker**.
Do not run two instances against the same database.

`.env`, `.venv`, `node_modules`, databases and runtime data are not committed.
Back up `data/` with the application stopped. This is single-user developer
software, not an authenticated multi-user or internet-facing service.

## Offline and security boundary

Install packages and download weights while online; runtime chat is local.
Ollama HTTP clients ignore environment proxies and reject non-loopback URLs.
Browser-origin and Host checks reject unexpected sites; output rendering does
not load remote images or enable navigation links. These are basic safeguards,
not a security sandbox or enterprise certification. No telemetry or contribution
collector is configured by this project. Never upload private documents into
issues, test fixtures, logs, or repository history.

## Test

```bash
cd backend
.venv/bin/python -m pytest -q
.venv/bin/ruff check app tests
cd ../frontend
npm test
npm run build
cd ../browser-extension
npm test
```

The local launcher `scripts/ollama.sh` accepts the CLI in PATH or the official
macOS application's embedded CLI. It binds to loopback, disables cloud, allows
one loaded model and one generation, and unloads idle weights after five minutes.
No login item or automatic system startup is installed by this script.

Automated tests use fake models and HTTP transports and do not require Ollama,
network access or weights. For a real-model smoke test after starting services:
`backend/.venv/bin/python scripts/smoke-local.py` from the repository root.
The smoke test uses fictional prompts; measurements are saved in gitignored
`data/`. Physical offline operation and broad model quality remain separate
acceptance items.
The packaged local UI is served by FastAPI on BACKEND_PORT with its API.
For hot-reload development use `bash scripts/dev.sh` on FRONTEND_PORT (default5173).
Both modes remain single-user local deployments, not internet production services.
