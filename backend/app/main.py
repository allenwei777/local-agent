"""App factory. Importing the module does not create files or open a database."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.agent.executor import Executor
from app.agent.toolbox import Tools
from app.browser_bridge import EXTENSION_ORIGIN, BrowserBridge
from app.chat_providers import ChatProviders
from app.config import Settings, get_settings
from app.images import ImageStore
from app.jobs import JobService
from app.knowledge import KnowledgeService
from app.ollama_client import OllamaChatModel, OllamaEmbeddingModel
from app.precheck import PRECHECK_NUM_CTX_CAP, material_char_limit, precheck
from app.precheck import make_router as make_precheck_router
from app.precheck_material_service import PrecheckMaterialService
from app.precheck_rag import RuleIndex
from app.precheck_review_service import PrecheckReviewService
from app.precheck_rule_authoring_service import PrecheckRuleAuthoringService
from app.precheck_rule_service import PrecheckRuleSetService
from app.precheck_worker_lock import PrecheckWorkerLock
from app.precheck_workflow import Workflow, make_workflow_router
from app.routes import (
    browser,
    chat_providers,
    chats,
    documents,
    images,
    jobs,
    memory,
    models,
    rule_studio,
    terminal,
)
from app.routes.precheck_materials import make_router as make_precheck_materials_router
from app.routes.precheck_reviews import make_router as make_precheck_reviews_router
from app.routes.precheck_rule_authoring import make_router as make_precheck_rule_authoring_router
from app.routes.precheck_rule_sets import make_router as make_precheck_rule_sets_router
from app.rule_studio_service import RuleStudioService
from app.store.browser import BrowserPairingStore
from app.store.chat_providers import ChatProviderRepository
from app.store.chats import ChatRepository
from app.store.db import get_connection
from app.store.device_credentials import platform_credential_store
from app.store.documents import DocumentRepository
from app.store.jobs import JobRepository
from app.store.memories import MemoryRepository
from app.store.precheck_materials import PrecheckMaterialRepository
from app.store.precheck_reviews import PrecheckReviewRepository
from app.store.precheck_rule_authoring import RuleAuthoringRepository
from app.store.precheck_rules import PrecheckRuleSetRepository
from app.store.rule_studio import RuleStudioRepository
from app.store.runs import RunRepository
from app.store.terminal import TerminalRepository
from app.store.vector_store import LanceDBStore
from app.terminal.service import TerminalService


def create_app(settings: Settings | None = None, chat_model=None) -> FastAPI:
    config = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        conn = get_connection(config)
        app.state.settings = config
        app.state.browser = BrowserBridge(store=BrowserPairingStore(conn))

        async def expire_browser_data():
            while True:
                await asyncio.sleep(5)
                app.state.browser.prune()

        browser_cleanup = asyncio.create_task(expire_browser_data())
        app.state.memories = MemoryRepository(conn)
        app.state.chat_repo = ChatRepository(conn)
        app.state.chat_image_store = ImageStore(conn, config)
        app.state.chat_model = chat_model or OllamaChatModel(config)
        app.state.chat_providers = ChatProviders(
            ChatProviderRepository(conn), config.local_agent_provider_credentials,
            platform_credential_store(),
        )
        app.state.chat_lock = asyncio.Lock()
        app.state.active_conversation = None
        app.state.knowledge = KnowledgeService(
            config, DocumentRepository(conn), LanceDBStore(config), OllamaEmbeddingModel(config)
        )
        await app.state.knowledge.start()
        app.state.runs = RunRepository(conn)
        app.state.agent = Executor(app.state.chat_model, Tools(app.state.knowledge), app.state.runs)
        app.state.auto_agent = Executor(
            app.state.chat_model, Tools(app.state.knowledge, allow_diagnostics=True), app.state.runs
        )
        app.state.jobs = JobService(app.state, JobRepository(conn))
        await app.state.jobs.start()
        app.state.terminal = TerminalService(app.state, TerminalRepository(conn))
        await app.state.terminal.start()
        app.state.rule_studio = RuleStudioService(
            RuleStudioRepository(config.db_path.with_name('rule-studio.db')))
        app.state.precheck_rule_sets = PrecheckRuleSetService(
            PrecheckRuleSetRepository(config.db_path.with_name('precheck-rules.db')))
        review_num_ctx = min(config.num_ctx, PRECHECK_NUM_CTX_CAP)
        app.state.rule_authoring = PrecheckRuleAuthoringService(
            RuleAuthoringRepository(config.db_path.with_name('precheck-rule-authoring.db')),
            app.state.precheck_rule_sets,
            model=config.llm_model,
            url=f"{config.ollama_base_url}/api/chat",
            options={'num_ctx': review_num_ctx},
            timeout=max(120.0, min(config.model_timeout_seconds, 180.0)),
        )
        app.state.rule_authoring.repo.recover()
        app.state.precheck_materials = PrecheckMaterialService(
            PrecheckMaterialRepository(config.db_path.with_name('precheck-materials.db')), config)
        app.state.precheck_reviews = PrecheckReviewService(
            PrecheckReviewRepository(config.db_path.with_name('precheck-reviews.db')),
            app.state.precheck_rule_sets,
            app.state.precheck_materials,
            model=config.llm_model,
            url=f"{config.ollama_base_url}/api/chat",
            options={'num_ctx': review_num_ctx},
            extract_timeout=max(120.0, min(config.model_timeout_seconds, 180.0)),
            max_material_chars=material_char_limit(review_num_ctx),
            retention_days=config.precheck_retention_days,
        )
        worker_lock = PrecheckWorkerLock(config.db_path.with_name("precheck-worker.lock"))
        worker_lock.acquire()
        app.state.precheck_worker_lock = worker_lock
        app.state.precheck_reviews.recover_interrupted()
        try:
            yield
        finally:
            app.state.chat_providers.close()
            lock_obj = getattr(app.state, "precheck_worker_lock", None)
            if lock_obj is not None:
                lock_obj.release()
                app.state.precheck_worker_lock = None
            browser_cleanup.cancel()
            await asyncio.gather(browser_cleanup, return_exceptions=True)
            for ws in list(app.state.browser.sockets):
                await ws.close(code=1001)
            app.state.browser.jobs.clear()
            await app.state.terminal.stop()
            await app.state.jobs.stop()
            await app.state.knowledge.stop()
            conn.close()

    app = FastAPI(
        title="local-agent", version="0.1.0-alpha.2", lifespan=lifespan, docs_url=None, redoc_url=None
    )  # Avoid documentation UI CDN dependencies.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"])

    @app.middleware("http")
    async def local_origin(request: Request, call_next):
        # Loopback is not authentication. Reject cross-site browser requests;
        # trusted CLI clients without Origin remain allowed in single-user mode.
        origin = request.headers.get("origin")
        allowed = {
            f"http://localhost:{config.frontend_port}",
            f"http://127.0.0.1:{config.frontend_port}",
            f"http://localhost:{config.backend_port}",
            f"http://127.0.0.1:{config.backend_port}",
        }
        extension = bool(EXTENSION_ORIGIN.fullmatch(origin or ""))
        provider_settings = request.url.path.startswith(chat_providers.PREFIX)
        if provider_settings and request.method != "GET" and origin not in allowed:
            from fastapi.responses import JSONResponse

            return JSONResponse({"detail": "请从本地工作台管理模型服务"}, status_code=403)
        if (
            request.url.path.startswith("/api/browser/")
            and request.method in {"POST", "DELETE"}
            and not extension
            and origin not in allowed
        ):
            from fastapi.responses import JSONResponse

            return JSONResponse({"detail": "浏览器操作必须从本地工作台发起"}, status_code=403)
        bridge_path = request.url.path.startswith("/api/browser/bridge/")
        if request.method == "OPTIONS" and extension and bridge_path:
            from fastapi.responses import Response

            return Response(
                status_code=204,
                headers={
                    "Access-Control-Allow-Origin": origin,
                    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                    "Access-Control-Allow-Headers": "Content-Type, Authorization",
                    "Vary": "Origin",
                },
            )
        if origin and origin not in allowed and not (extension and bridge_path):
            from fastapi.responses import JSONResponse

            return JSONResponse({"detail": "Cross-origin requests are blocked."}, status_code=403)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; connect-src 'self'; img-src 'self' data:; font-src 'self' data:; "
            "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        if extension and bridge_path:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
        if request.url.path.startswith("/api/browser/") or provider_settings:
            response.headers["Cache-Control"] = "no-store"
        return response

    app.include_router(models.router)
    app.include_router(chat_providers.router)
    app.include_router(chats.router)
    app.include_router(images.router)
    app.include_router(documents.router)
    app.include_router(jobs.router)
    app.include_router(memory.router)
    app.include_router(browser.router)
    app.include_router(terminal.router)
    rule_index = RuleIndex()

    precheck_model = config.llm_model
    precheck_url = f"{config.ollama_base_url}/api/chat"
    # Qwen4 reference uses 48k chars inside a 65536-token precheck window; smaller
    # configured contexts scale the material limit down rather than truncating silently.
    precheck_num_ctx = min(config.num_ctx, PRECHECK_NUM_CTX_CAP)
    precheck_max_chars = material_char_limit(precheck_num_ctx)
    precheck_options = {'num_ctx': precheck_num_ctx}
    precheck_timeout = max(120.0, min(config.model_timeout_seconds, 180.0))

    async def run_precheck(data):
        return await precheck(data, rule_index, model=precheck_model, url=precheck_url,
                              options=precheck_options)

    app.include_router(make_precheck_router(run_precheck, deadline=precheck_timeout,
                                            max_material_chars=precheck_max_chars))
    app.include_router(make_workflow_router(Workflow(
        config.db_path.with_name('precheck-workflows.db'),
        model=precheck_model,
        url=precheck_url,
        options=precheck_options,
        extract_timeout=precheck_timeout,
        max_material_chars=precheck_max_chars,
    )))
    app.include_router(make_precheck_rule_sets_router(lambda: app.state.precheck_rule_sets))
    app.include_router(make_precheck_rule_authoring_router(lambda: app.state.rule_authoring))
    app.include_router(make_precheck_materials_router(lambda: app.state.precheck_materials))
    app.include_router(make_precheck_reviews_router(lambda: app.state.precheck_reviews))
    app.include_router(rule_studio.make_router(lambda: app.state.rule_studio))

    @app.get("/api/runs")
    async def list_runs(request: Request):
        rows = request.app.state.runs.conn.execute(
            "SELECT r.*,c.title FROM runs r JOIN conversations c ON r.conversation_id=c.conversation_id ORDER BY r.created_at DESC LIMIT 100"
        )
        return {"runs": [dict(row) for row in rows]}

    @app.get("/api/runs/{key}")
    async def run_detail(key: str, request: Request):
        from fastapi import HTTPException

        result = request.app.state.runs.get(key)
        if not result:
            raise HTTPException(404, "Run not found")
        return result

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok", "phase": 3, "knowledge_base": True, "agent": True}

    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{route:path}", include_in_schema=False)
        async def web(route: str):
            if route not in {"", "documents", "runs", "jobs", "terminal", "browser", "memory", "precheck", "rules", "providers"}:
                raise HTTPException(404, "Not found")
            return FileResponse(dist / "index.html")

    return app


app = create_app()
