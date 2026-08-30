"""Thread-safe staging queue with de-duplication and file lock management."""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path
from queue import Empty, Queue
from typing import Optional


class QueueManager:
    """Coordinates ingestion of scanned documents into the OCR pipeline."""

    ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".tiff", ".tif"}

    def __init__(self) -> None:
        self._queue: Queue = Queue()
        self._content_hashes: set[str] = set()
        self._lock = threading.Lock()
        self._file_locks: dict[str, threading.Lock] = {}
        self._file_locks_guard = threading.Lock()

    def _content_hash(self, path: Path) -> str:
        digest = hashlib.md5(usedforsecurity=False)
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def is_duplicate(self, path: Path) -> bool:
        try:
            digest = self._content_hash(path)
        except OSError:
            return True
        with self._lock:
            if digest in self._content_hashes:
                return True
            self._content_hashes.add(digest)
            return False

    def enqueue(self, path: str | Path) -> bool:
        path = Path(path).resolve()
        if path.suffix.lower() not in self.ALLOWED_EXTENSIONS:
            return False
        if self.is_duplicate(path):
            return False
        self._queue.put(path)
        return True

    def get_next(self, timeout: float = 1.0) -> Optional[Path]:
        try:
            return self._queue.get(timeout=timeout)
        except Empty:
            return None

    def task_done(self) -> None:
        self._queue.task_done()

    def depth(self) -> int:
        return self._queue.qsize()

    def acquire_file_lock(self, path: Path) -> bool:
        key = str(path.resolve())
        with self._file_locks_guard:
            if key in self._file_locks:
                return False
            self._file_locks[key] = threading.Lock()
        self._file_locks[key].acquire()
        return True

    def release_file_lock(self, path: Path) -> None:
        key = str(path.resolve())
        with self._file_locks_guard:
            lock = self._file_locks.pop(key, None)
        if lock:
            lock.release()
