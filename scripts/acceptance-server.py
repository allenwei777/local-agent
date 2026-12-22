"""Isolated local acceptance server. Reuses installed models, never user databases."""

import argparse
import signal
import sys
from pathlib import Path

# Test servers must not inherit the launching shell's blocked TERM mask.
signal.signal(signal.SIGTERM, signal.SIG_DFL)
signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM, signal.SIGINT})

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import uvicorn  # noqa: E402
from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--data-dir", required=True)
parser.add_argument("--port", type=int, default=8018)
parser.add_argument(
    "--fail-first-index",
    action="store_true",
    help="Synthetic indexing outage, then real local embedding on retry",
)
args = parser.parse_args()
root = Path(args.data_dir).resolve()
root.mkdir(parents=True, exist_ok=True)
settings = Settings(
    _env_file=None,
    backend_port=args.port,
    data_dir=root,
    db_path=root / "studio.db",
    lancedb_dir=root / "lance",
    terminal_workspace=root,
    model_timeout_seconds=90,
)
application = create_app(settings)
if args.fail_first_index:
    from contextlib import asynccontextmanager

    original = application.router.lifespan_context

    @asynccontextmanager
    async def fault_lifespan(app):
        async with original(app):
            real = app.state.knowledge.embedding

            class FailOnce:
                failed = False

                async def aembed(self, texts):
                    if not self.failed:
                        self.failed = True
                        raise ValueError("Synthetic acceptance indexing outage")
                    return await real.aembed(texts)

            app.state.knowledge.embedding = FailOnce()
            yield

    application.router.lifespan_context = fault_lifespan
uvicorn.run(application, host="127.0.0.1", port=args.port, log_level="warning")
