"""Watchdog-based monitor for a local or mounted scanner drop folder."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from loguru import logger
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from .queue_manager import QueueManager

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".tiff", ".tif"}


class _DropHandler(FileSystemEventHandler):
    def __init__(self, queue: QueueManager, on_event: Callable[[Path], None]) -> None:
        self.queue = queue
        self.on_event = on_event

    def _handle(self, path: str) -> None:
        file_path = Path(path)
        if file_path.suffix.lower() not in ALLOWED_EXTENSIONS:
            return
        if self.queue.enqueue(file_path):
            self.on_event(file_path)

    def on_created(self, event) -> None:
        if not event.is_directory:
            self._handle(event.src_path)

    def on_moved(self, event) -> None:
        if not event.is_directory:
            self._handle(event.dest_path)


class FolderWatcher:
    """Continuously watches a scanner drop directory and feeds the queue."""

    def __init__(self, queue: QueueManager, drop_dir: Optional[Path] = None) -> None:
        from ..config import settings

        self.queue = queue
        self.drop_dir = Path(drop_dir or settings.SCAN_DROP_DIR)
        self.drop_dir.mkdir(parents=True, exist_ok=True)
        self._observer: Optional[Observer] = None

    def _dispatch(self, path: Path) -> None:
        logger.info("New scanner file detected: {}", path)

    def start(self) -> None:
        if self._observer is not None:
            return
        handler = _DropHandler(self.queue, self._dispatch)
        self._observer = Observer()
        self._observer.schedule(handler, str(self.drop_dir), recursive=False)
        self._observer.start()
        logger.info("Folder watcher started on {}", self.drop_dir)

    def stop(self) -> None:
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=5)
            self._observer = None
            logger.info("Folder watcher stopped")

    def scan_existing(self) -> int:
        count = 0
        for child in self.drop_dir.iterdir():
            if child.is_file() and child.suffix.lower() in ALLOWED_EXTENSIONS:
                if self.queue.enqueue(child):
                    count += 1
        logger.info("Queued {} existing files from {}", count, self.drop_dir)
        return count
