"""Single-worker guard for the local precheck task worker."""

from __future__ import annotations

from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None


class PrecheckWorkerLock:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._handle = None
        self._locked = False

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+")
        if fcntl is not None:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                handle.close()
                raise RuntimeError("材料预审任务仅支持单 worker，检测到另一个后端实例正在运行") from exc
        self._handle = handle
        self._locked = True

    def release(self) -> None:
        if self._handle is None:
            return
        if self._locked and fcntl is not None:
            try:
                fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        self._handle.close()
        self._handle = None
        self._locked = False
