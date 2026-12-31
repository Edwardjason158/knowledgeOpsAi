"""Encrypted-at-rest storage for integration credentials (GitHub PAT, Gmail refresh token)."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.core.errors import AppError


class TokenStore:
    def __init__(self, data_dir: Path, encryption_key: str = ""):
        self._dir = Path(data_dir)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._file = self._dir / "credentials.enc"
        self._lock = threading.Lock()
        self._fernet = Fernet(self._load_key(encryption_key))

    def _load_key(self, configured: str) -> bytes:
        if configured:
            return configured.encode()
        key_file = self._dir / "secret.key"
        if key_file.exists():
            return key_file.read_bytes().strip()
        key = Fernet.generate_key()
        key_file.write_bytes(key)
        try:
            os.chmod(key_file, 0o600)
        except OSError:  # pragma: no cover - best effort on Windows
            pass
        return key

    def _read_all(self) -> dict[str, Any]:
        if not self._file.exists():
            return {}
        try:
            return json.loads(self._fernet.decrypt(self._file.read_bytes()))
        except (InvalidToken, ValueError) as exc:
            raise AppError(
                "Stored credentials could not be decrypted (encryption key changed?). "
                "Disconnect and reconnect the integrations.",
                code="credentials_unreadable",
            ) from exc

    def _write_all(self, data: dict[str, Any]) -> None:
        self._file.write_bytes(self._fernet.encrypt(json.dumps(data).encode()))

    def get(self, provider: str) -> dict[str, Any] | None:
        with self._lock:
            return self._read_all().get(provider)

    def set(self, provider: str, value: dict[str, Any]) -> None:
        with self._lock:
            data = self._read_all()
            data[provider] = value
            self._write_all(data)

    def delete(self, provider: str) -> None:
        with self._lock:
            data = self._read_all()
            if data.pop(provider, None) is not None:
                self._write_all(data)
