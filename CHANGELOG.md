# Changelog

All notable changes to this project are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Frontend tooling

- Upgrade to Vite 8 and Vitest 5 and preserve the React, math, and highlighting bundles with Rolldown's chunk groups. Use Node 22 (at least 22.12) or Node 24 LTS to run the frontend checks.

### Model services
- Added local provider profiles with user-supplied in-memory keys, a SiliconFlow preset and custom OpenAI-compatible endpoints. Manual model discovery and confirmed fixed-text streaming checks are optional. Workbench chat defaults to Ollama and supports confirmed text requests to user-configured online models, with local SSE history and provider-bound conversations.

- Added local recovery for online conversations, separate in-tab drafts, one-click retry with an independently preserved draft, and optional startup credentials bound to the saved provider ID and address. Credential-only updates preserve the conversation binding.
- Verified local Ollama chat, embeddings and cited knowledge retrieval with online profiles configured. Added simulated gateway compatibility and request-scope regression coverage. The maintainer passed a basic live SiliconFlow smoke check. Real custom gateway verification is pending.
- Enabled model switching within an online conversation. Recent completed text turns can be sent after separate, destination-bound consent. Each turn records the model actually used.

- Added optional per-device API key storage using macOS Keychain or Windows Credential Manager with local-machine persistence.

### Material precheck
- Added a domain-pack abstraction for material precheck and two built-in packs: activity registration (legacy-compatible default) and invoice. Domain packs define allowed fields, events, scopes, rule kinds, formats and numeric fields; rule sets without `domain` remain compatible.
- Added the invoice pack with invoice number/date formats, numeric ranges and a deterministic `sum` formula rule (`价税合计 = 金额 + 税额` with tolerance). Fact extraction schemas/prompts and rule evaluation now resolve fields from the frozen rule set's domain; invoice result status adds `计算错误` without blocking confirmation.
- Rule authoring sessions record the chosen material domain, expose `GET /api/precheck/rule-authoring/domains`, and expose `domain_config` for UI field/rule pickers. Material precheck task inputs validate event/applicant against the selected rule set's domain and pass the domain pack to extraction. Added `examples/precheck-invoice/rule-set.json` and backend/frontend tests.
- Converged rule authoring into the material-precheck page as the **Rule authoring** submodule and removed the standalone sidebar entry; legacy `/rules` redirects to `/precheck/rules`. Material precheck now selects only frozen rule-set versions published from this module.
- Added conversational rule authoring (`/api/precheck/rule-authoring`): natural-language messages are saved into the requirement source, the local model clarifies and drafts an Aim 3 rule set, human revisions append new revisions, and explicit digest-checked confirmation publishes a frozen version into `precheck-rules.db` with an origin record (`session_id`, revision, draft SHA, model). Drafts stay in `precheck-rule-authoring.db`; unpublished drafts never appear in material precheck.
- Added rule-authoring tests for conversation persistence, generation failure visibility, structural validation, human revision, idempotent publication, version bumping after publication, and publication-origin integration; frontend tests cover constraint defaults, stale-draft blocking and publish gates.
- Material precheck now follows the configured local `LLM_MODEL` instead of hardcoding
  `qwen3:14b`, uses up to 65536 tokens of context on large-model deployments, and raises
  the material text limit to 48000 characters; smaller configured contexts automatically
  scale the effective limit down rather than truncating silently. Extraction keeps a
  120–180 second timeout derived from model timeout, and the UI shows the effective limit
  in the page header plus a red counter and blocking error when over limit. The four-step
  synthetic-rule workflow, rule citations, checkpoint resume and human confirmation are
  unchanged.

## [0.1.0-alpha.2] - 2026-12-23

### Verification and release
- Completed clean-environment acceptance from a fresh remote clone: README install,
  model preparation commands, backend/frontend/extension tests, public-source guard,
  isolated startup, sample document indexing, and a first auto-mode knowledge answer
  with four citations. Details and boundaries are recorded in `docs/release-checklist.md`.
- Audited release readiness: verified MIT license, repository metadata, ignore rules,
  branch-protection checks, green CI, release workflow behavior, and version alignment
  for the `v0.1.0-alpha.2` pre-release. The Release workflow now publishes the matching
  `CHANGELOG.md` section (with a generated-notes fallback) instead of only a compare link.
- Marked the clean-environment and documentation gates complete in
  `docs/alpha-beta-quality.md`; failure-recovery and runtime gates remain open, so this is
  still a Developer Alpha pre-release rather than a Beta/stable claim.

### Retrieval
- Documented auto-mode knowledge probing (trigger conditions, cosine cutoff, RRF fallback,
  calibration boundary and regression test) in README/README.en/README.html and
  `docs/knowledge-design.md`.
- Auto work mode now probes ready knowledge-base documents for ordinary questions using a
  cosine-distance cutoff and falls back to plain chat when nothing is relevant, so topical
  questions can retrieve knowledge without explicitly mentioning “文档” or “知识库”.

### Interface
- Simplified the knowledge base into a file manager: drag-and-drop multi-file import with
  expanded supported file types, file search, type badges and status pills, rename/reindex/
  delete actions, and a restored side-by-side source preview panel; added
  `PATCH /api/documents/{id}` for renaming.

### Documentation and packaging
- Audited project documentation against current code and synced outdated statements:
  README/README.en/README.html knowledge formats and page import behavior, architecture
  modules/data flow/SQLite records, knowledge design formats/API/security, setup versions
  and Agent tools, models reference deployment, roadmap checkboxes, workbench layout,
  problem log, acceptance snapshot note, and evolution history.
- Restyled the GitHub README to match the GitHub Pages visual system: theme-aware SVG hero
  banner, dark status/nav pills, GitHub alert callout, split capability tables, numbered section
  eyebrows, and a centered footer.
- Added an English UI preview image for the English site and `README.en.md`; the homepage now
  swaps its preview image with the selected site language.
- Added dark/light theme switching and Chinese/English switching to both GitHub Pages pages,
  with localStorage persistence, system preference fallback, bilingual titles/descriptions,
  light-theme terminal contrast, and mobile-safe header controls.
- Added CI and release badges to both READMEs plus a rule-studio interface preview (also in
  `README.html`); reworded Aim 2 docs to remove the internal-knowledge-base reference.
- Added MIT license/repository metadata to `frontend/package.json` and
  `browser-extension/package.json`.
- Added `THIRD_PARTY_NOTICES.md` summarizing direct dependency licenses and linked it from
  `CONTRIBUTING.md`.
- Synced `README.md`, `README.en.md`, and `README.html` with current code: auto work-mode
  routing, model/generation controls, vision image uploads, expanded document formats,
  rule studio coverage, revised boundaries, and updated verification commands.
- Rebuilt the GitHub Pages landing page and tech-stack page on the VoltAgent DESIGN.md
  system from VoltAgent/awesome-design-md: #101010 canvas, single #00d992 accent, 1px
  hairline cards, Inter + mono type scale, 6px buttons / 8px cards, dashed section dividers,
  versioned CSS URLs, and a mobile hamburger overlay with pinned CTA (verified at 390px).
- Refreshed the README and website preview screenshot from the current new-chat home page,
  captured with an isolated empty database (no conversation history).
- Added a static GitHub Pages site under `site/` with a landing page and full tech-stack page
  (Qwen4-35B-A3B / NVFP4, Ollama + Apple MLX, streaming PLE / MTP, KV quantization,
  reference deployment guard chain, application layer and local measurements), deployed by
  `.github/workflows/pages.yml`; READMEs now include a concise tech-stack summary and website link.

## [0.1.0-alpha.1] - 2026-12-22

### Open-source readiness
- Added `SECURITY.md`, `CODE_OF_CONDUCT.md`, `.github/CODEOWNERS`, Dependabot, issue
  template config and labels, `.editorconfig`, `.gitattributes`, unified repository links
  and GitHub repository description/topics.
- Hardened CI with read-only permissions, concurrency cancellation, pip/npm caching,
  a Python 3.11/3.12/3.14 matrix, linting for `tests/` and `scripts/`, and a
  tag-triggered GitHub Release workflow; fixed existing first-run lint failures.
- Fixed `scripts/check-public.py` so non-URL snippets and reviewed documentation images
  no longer abort or fail the guard.
- Added a plain-text `GET /api/precheck/workflows/rules` endpoint for the built-in rule source.

### Aim 2 Step 2-7 rule studio
- Added a rule studio that turns a pasted PRD into checkable rules: paragraph-numbered
  extraction with strict JSON ingress, one call and no repair, structural validation
  reusing the Step 1 contract.
- Added append-only revisions and confirmed versions: revisions must build on the latest
  draft, confirmation requires a valid structure plus a matching draft digest, and versions
  are never rewritten.
- Added execution against a confirmed version only: required-field presence per scope with
  one-level exceptions, six per-field verdicts, three overall verdicts, and explicit refusal
  on conflict, ambiguity or missing basis.
- Added source change handling (new revision, old version still executable, re-confirmation
  required) and interruption recovery (cancelled or restarted extractions fail instead of
  resuming silently).
- Added `/rules` page with three flat panes, container-query folding, per-row rule editing,
  whole-draft JSON editing, confirmation gate and execution history; it stores no business
  data and only remembers the last session id.
- Added `scripts/eval-rule-extraction.py` (same six synthetic cases, v1 4/6 exact rule match,
  v2 6/6 with coverage normalization) and `scripts/acceptance-rule-studio.py` (18 assertions
  against the real server and a real local model).
- Verified 24 rule-studio tests, existing backend regression, ruff, frontend build, and
  browser walk-through on the built-in browser; the first acceptance run had one wrong
  assertion in the script itself, fixed before the 18/18 pass.
- Limits: two fields only, presence only (no format, length or truth), single machine with no
  identity signature, six author-written samples are not a generalization benchmark.

### Aim 2 Step 1 rule contract
- Added a pure-standard-library rule/issue/source-coverage validator, strict JSON ingress,
  bounded counts and source text, one-level exception references and snapshot hashes.
- Added four synthetic reference cases, an offline CLI with negative checks and a semantic
  error control, and 45 focused tests; 217 backend regression tests passed.
- Structural validity never means semantic correctness, confirmation or execution.
  No model calls, new API/UI or change to the material precheck workflow.

### Responsive navigation
- Replaced the fixed 268 px sidebar with a viewport-based width bounded to 196–224 px.
- Added an accessible collapse/expand button and a 64 px icon rail; windows at or below
  760 px default to the rail and can still expand navigation manually.
- Retained accessible labels/tooltips and clipped long menu text rather than wrapping it.
- Verified 25 frontend tests/build, browser widths 390/600/760/960/1110/1200/1440 px,
  collapse/expand, navigation to the knowledge page and no document horizontal overflow.

### Long-document import foundation
- Raised the per-file limit to configurable 32 MB and added merged multi-file import;
  each filename becomes a volume heading and segment title.
- Added structure segments, per-segment chunking, paginated document preview and
  chunk-target lookup; existing citation links now open a chunk window.
- Made embedding indexing resumable in batches; reindex explicitly resets progress.
- Added a chat composer attachment entry; uploaded files remain in the local
  knowledge base but retrieval is scoped to the current conversation by
  `document_ids`. Legacy conversations without a scope keep searching all ready documents.
- Set `NUM_CTX` / `OLLAMA_CONTEXT_LENGTH` baseline to 16384 for long-document work.
- Verified with backend tests, frontend tests/build, API paging and browser outline/paging.
- Hierarchical summaries and global book Q&A remain unimplemented (batch 2+).

### Browser reader connection simplification
- One-time saved pairing; MV3 service worker WebSocket/reconnect without a control page.
- Backend retains only extension origin/token hash; raw page jobs remain ephemeral and lost work is not replayed.
- First-site optional permissions surface via badge/workbench; simplified daily UI and tested actual background entry with Chrome mocks.
- Real updated-Chrome lifecycle acceptance remains pending manual reload/migration; no authenticated-site content used as fixture.

### Optional browser reader (experimental)
- Added scoped MV3 extension, explicit local pairing and ephemeral read jobs, same-profile new tabs,
  fixed isolated visible-text extraction and local-model analysis without tools or chat persistence.
- Added expiry/revocation, origin-bound bridge authorization and separate dynamic host permission;
  no cookie/storage capture, page clicks/submits, network headers or arbitrary model JavaScript.
- API, synthetic-DOM/Chrome mocks and workbench UI validated; real extension installation and
  authenticated same-profile navigation remain a manual acceptance gate.

### Quality closure
- Added canonical terminal result contract separating planning, command execution and target verification;
  persisted verification outcome, conservatively adapted legacy records, separated model interpretation.
- Fixed successful no-match display, no-output exit visibility and stray zero; unified lsof field formats.
- Added isolated real API/subprocess/restart runners, browser chat/RAG/terminal acceptance and synthetic
  indexing failure/retry test. No clean-environment installation claim.
- Ran actual production quick/deep routes on 10 public cases each, including four new variants;
  saved complete outputs, timings and human conclusion/rationale adjudication. Deep exact arithmetic
  is not a general reasoning gain; known commonsense failures remain.

### Latest workbench and reliability changes
- Merged navigation and recent conversations into one sidebar; removed duplicate new/search controls.
- Added question-anchor navigation and bounded context usage; retained complete SQLite history.
- Added terminal conversation rename/delete, rejecting deletion with active tasks.
- Fixed history/menu row alignment and horizontal overflow, bounded question-directory scrolling,
  and restored terminal command/output typography without dialogue bubbles/avatars.
- Added opt-in thinking and exact verification for full-match decimal comparisons / ASCII letter counts.
- Added a seven-case local evaluation script. Draft-review remains experimental and is not routed
  into normal chat because it regressed correct answers. Keyword match totals are not accuracy.
- Audited documentation: added navigation, evolution, issue/decision log and failed reasoning
  experiments; corrected stale current-state descriptions and marked historical plans explicitly.

The entries below preserve earlier iterations; replaced layouts and confirmation policies are
historical, not simultaneous current guarantees. See docs/README.md for current reading order.


### Added
- The console now has a Doubao-Work-style layout: a fixed left nav, a conversation list
  (`GET /api/terminal/conversations`, title from the first request, count and time) that switches
  the console back to any earlier conversation with its own transcript and context usage, and a
  right summary panel (context bar, current conversation, latest executions, policy notes).
- Terminal conversations: every task now belongs to a `conversation_id`, follow-up history is
  read only from that conversation, and "新开对话" (`POST /api/terminal/conversation`) starts a
  clean window instead of stacking context forever.
- Context usage is visible: `GET /api/terminal/conversation` (and the console status line) report
  the fixed prompt bytes, the history bytes actually sent after trimming, the raw history size,
  the budget, the remaining bytes and the percentage, plus how many turns are kept.

### Changed
- The terminal now accounts for the model's context window instead of silently overflowing it:
  `prompt_budget()` (= `num_ctx - num_predict - 512`, the same byte-as-token convention used by
  chat and the agent) is checked before planning; a prompt that cannot fit fails with the exact
  numbers and advice to shorten or raise NUM_CTX, and otherwise the oldest transcript turns are
  dropped until the history fits. Summary evidence length is now `min(3000, remaining budget)`
  rather than a fixed 3000 characters.
- Confirmation is now decided by effects, not by a tool whitelist: a "look at something"
  request (查看/看看/查询/列出/是什么/多少/版本/状态…) executes directly unless any step can
  write, delete, install, change settings or reach the network (`writes_anything()`), in which
  case it still asks. `observation` plans are audited as `{"auto_observe": true}` and are
  re-verified before launch. This ends the "one tool, one whitelist entry" treadmill.
- Version questions no longer depend on a fixed tool table: the single tool name in the
  sentence that actually resolves on the machine is used (`python`→`python3`, `pip`→`pip3`,
  `nodejs`→`node`), so "我的python 版本呢？" answers "Python 版本：3.9.6" without a click.
- Read-only shell scripts now run without confirmation as a matter of principle rather than a
  per-tool whitelist: `read_only_script()` strips allowed redirects, rejects command
  substitution, pipes, chaining and any mutating segment, then proves every segment starts
  from a trusted absolute program with read-only arguments. Pure-read pipelines such as
  `ls <dirs> | grep -Ei '...'`, `which a; which b`, `find` and `2>/dev/null` therefore skip the
  approval card, while anything that could write, install or reach the network still asks.
- Read-only steps that exit non-zero (grep/find/lsof "no match") no longer count as failures,
  and an all-no-match plan reports "没有找到匹配项" instead of a red error line.
- BSD `grep` alternation is normalised (`grep -i 'a\|b'` -> `grep -Ei 'a|b'`).
- "What software/databases are installed" plans have their `ls <dirs>` scope completed with the
  real install dirs from PATH (e.g. Homebrew's `/opt/homebrew/bin`), so MySQL is found instead
  of reported missing.
- Read-only terminal queries run without a confirmation click: only provable read-only
  `exec` invocations (known system programs with whitelisted arguments) are auto-approved and
  audited as `{"auto_readonly": true}`; shell, scripts, unknown programs and anything that may
  write files, change settings, install software or use the network still require confirmation.
- The confirmation card now states consequences in plain language (read-only / may write or
  overwrite files / may delete files / may install software / may change system settings / may
  reach the network) and folds the command text under "查看即将执行的命令".
- Terminal replies lead with a deterministic result line (architecture, RAM in GiB, CPU model,
  macOS version, git branch/clean state) taken from real stdout; the model explanation is a
  short supplement, and raw output plus the command stay folded.

### Fixed
- "X 版本号" requests use a deterministic read-only path: the tool is resolved against the
  user's own toolchains (nvm default version, Volta, ~/.local/bin, ~/.cargo/bin) instead of
  asking the model to `which` it, so `node --version` answers instantly without a click.
- A failed step now reports the command name, exit code and first stderr line instead of a
  generic "命令退出码非零", so the console says why nothing was executed.
- CPU-model requests no longer answer with `uname -m` (architecture): the plan is normalized to
  `sysctl -n machdep.cpu.brand_string`.
- The console keeps following new output when the tab is in the background, where
  `requestAnimationFrame` is paused (timers plus ResizeObserver now drive the scroll).
- Terminal console readability: requests and AI replies render as dialogue bubbles inside
  the terminal window; the pending decision is an amber "需要你确认才执行" card with large
  `执行 (y)` / `取消 (n)` buttons plus a hint bar above the input. Decorative traffic-light
  dots were removed because they were non-functional.
- The console now auto-scrolls to the newest content (new request, generated plan, streamed
  output, approval state); following pauses only while you scroll up and resumes at the bottom.

### Fixed
- AI terminal now plans/executes confirmed local TCP port diagnostics with strict integer
  targets and persisted facts; local lookup does not need networking. Shared lsof result
  parsing distinguishes no visible listener from permission/warning/timeout failure.
- Unsupported planning errors are backend-owned rather than unverified model explanations;
  target mismatch never executes another port, existing approval bindings remain mandatory.

### Added
- Generated terminal V3: model-generated actual exec/argv or full shell script plans instead
  of a fixed functional catalog. Exact plan review, account/high-risk/network acknowledgements
  persist before execution. No OS sandbox or network isolation is implied.
- Direct system/development commands and reviewed shell pipelines/redirection, bounded
  runtime/output, no shell initialization, pipefail and deterministic memory-unit formatting.
- Terminal console UI: macOS-style window with one chronological scrollback and a bottom
  dialogue input; `y`/`n` confirms a pending plan in conversation, `↑`/`↓` recalls input
  history, and bounded recent transcript context supports follow-up questions.
- `GET /api/terminal/transcript` for the console scrollback; free text is always model-planned,
  never executed as a literal shell line.
- Confirmed AI terminal: local-model planning into a fixed read-only catalog, immutable
  hash-bound ten-minute approval, backend execution and separate output/model explanation.
- Project-directory/Git-status/diff-stat/recent-log/version actions, bounded stdout/stderr,
  exit codes, cancellation, process-group cleanup and restart interruption; no arbitrary shell.
- Terminal plan review/history/replan UI, confirmation idempotency and security regressions.
- Persistent background task center with service-owned worker, durable queue/results/events,
  explicit cancellation/retry and restart interruption handling independent of browser lifetime.
- Per-job opt-in read-only TCP listener/system diagnostics with fixed commands, time/output
  bounds and subprocess cleanup; no arbitrary shell, GUI control or process termination.
- Task result UI with two-second status polling, collapsed tool facts and persisted knowledge
  citations; regression coverage for immediate cancellation and required tools after retrieval.
- Project scaffold: FastAPI backend, React + Vite frontend, LanceDB + SQLite storage layer.
- Pluggable interfaces for model backend, vector store and repositories.
- Markdown indexing queue, local embeddings, LanceDB/FTS5 hybrid retrieval and persisted citations.
- Bounded model-driven Agent loop with safe calculator, local search/read tools and durable events.
- Knowledge library upload/status/reindex/preview/delete UI.
- Session rename/search/export, restored selection, execution inspection and temperature/mode controls.
- Phase 1 local SSE chat with installed-model selection and SQLite history.
- Cancellation, partial/error states, conservative context budget and local-only guards.
- Fake-model API/adapter tests and frontend SSE regression tests.

[Unreleased]: https://github.com/allenwei777/local-agent/compare/v0.1.0-alpha.2...HEAD
[0.1.0-alpha.2]: https://github.com/allenwei777/local-agent/releases/tag/v0.1.0-alpha.2
[0.1.0-alpha.1]: https://github.com/allenwei777/local-agent/releases/tag/v0.1.0-alpha.1
