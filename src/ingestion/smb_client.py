"""SMBv2/v3 scanner share client for automated document ingestion."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from loguru import logger

from ..config import settings

try:
    from smbprotocol import smbclient
    from smbprotocol.exceptions import SMBException
except Exception:  # noqa: BLE001
    smbclient = None
    SMBException = Exception


class SMBScannerClient:
    """Pull documents from a Windows/NAS/MFP SMB scanner drop share."""

    def __init__(self) -> None:
        self.host = settings.SMB_HOST
        self.share = settings.SMB_SHARE
        self.user = settings.SMB_USER
        self.password = settings.SMB_PASSWORD
        self.domain = settings.SMB_DOMAIN
        self.port = settings.SMB_PORT
        self.remote_subdir = settings.SMB_REMOTE_SUBDIR
        self.archive_dir = settings.SMB_ARCHIVE_DIR
        self._session_ready = False

    def _root(self) -> str:
        path = f"//{self.host}/{self.share}"
        if self.remote_subdir:
            path = f"{path}/{self.remote_subdir.strip('/')}"
        return path

    def connect(self) -> bool:
        if smbclient is None:
            logger.error("smbprotocol is not installed")
            return False
        if not self.host or not self.share:
            logger.error("SMB_HOST and SMB_SHARE must be configured")
            return False
        try:
            smbclient.register_session(
                server=self.host,
                username=self.user or "",
                password=self.password or "",
                domain=self.domain or "",
                port=self.port,
            )
            self._session_ready = True
            logger.info("Connected to SMB share {}", self._root())
            return True
        except SMBException as exc:
            logger.error("SMB connection failed: {}", exc)
            return False

    def _is_released(self, remote_path: str, retries: int = 3, wait: float = 1.0) -> bool:
        previous = None
        for _ in range(retries):
            try:
                info = smbclient.stat(remote_path)
                current = info.st_size
            except SMBException:
                return False
            if previous is not None and current == previous and current > 0:
                return True
            previous = current
            time.sleep(wait)
        return previous is not None and previous > 0

    def list_new_files(self) -> list[str]:
        if not self._session_ready and not self.connect():
            return []
        root = self._root()
        found: list[str] = []
        try:
            for entry in smbclient.scandir(root):
                if entry.is_dir():
                    continue
                name = entry.name
                if Path(name).suffix.lower() not in {
                    ".pdf", ".png", ".jpg", ".jpeg", ".tiff", ".tif"
                }:
                    continue
                remote_path = f"{root}/{name}"
                if self._is_released(remote_path):
                    found.append(remote_path)
        except SMBException as exc:
            logger.error("SMB scandir failed: {}", exc)
        return found

    def download_file(self, remote_path: str, local_staging: Path) -> Optional[Path]:
        local_staging.mkdir(parents=True, exist_ok=True)
        destination = local_staging / Path(remote_path).name
        try:
            with smbclient.open_file(remote_path, mode="rb") as remote:
                data = remote.read()
            destination.write_bytes(data)
            logger.info("Downloaded {} -> {}", remote_path, destination)
            return destination
        except SMBException as exc:
            logger.error("Failed to download {}: {}", remote_path, exc)
            return None

    def archive_remote_file(self, remote_path: str, status: str) -> bool:
        if not self._session_ready and not self.connect():
            return False
        root = self._root()
        target_dir = f"{root}/{self.archive_dir}/{status}"
        try:
            smbclient.makedirs(target_dir, exist_ok=True)
            destination = f"{target_dir}/{Path(remote_path).name}"
            smbclient.rename(remote_path, destination)
            logger.info("Archived {} -> {}", remote_path, destination)
            return True
        except SMBException as exc:
            logger.error("Failed to archive {}: {}", remote_path, exc)
            return False

    def health(self) -> dict:
        ok = self.connect()
        return {"smb_enabled": settings.smb_enabled, "connected": ok}
