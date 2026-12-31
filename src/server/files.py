"""The audio files of a table, kept only while anyone's at it: the DM's app puts them here and the players' fetch
them (core/table_audio.py). Each is known by its SHA-256, which only the people at the table are told."""
from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
from pathlib import Path

MAX_FILE = 100 * 2 ** 20    # as core/table_audio.py's
MAX_TOTAL = 500 * 2 ** 20   # the oldest go to make room
_ID = re.compile(r"[0-9a-f]{64}")


class Refused(Exception):
    def __init__(self, status: int, why: str) -> None:
        super().__init__(why)
        self.status = status


class FileStore:
    def __init__(self) -> None:
        self._folder: Path | None = None

    def find(self, file_id: str) -> Path | None:
        path = self._folder / file_id if self._folder and _ID.fullmatch(file_id) else None
        return path if path and path.is_file() else None

    async def put(self, file_id: str, size: int, chunks) -> None:
        if not _ID.fullmatch(file_id):
            raise Refused(400, "that isn't a file's id")
        if not 0 < size <= MAX_FILE:
            raise Refused(413, "too big")
        if self._folder is None:
            self._folder = Path(tempfile.mkdtemp(prefix="table-audio-"))
        self._make_room(size)
        digest, got = hashlib.sha256(), 0
        part = tempfile.NamedTemporaryFile(dir=self._folder, suffix=".part", delete=False)
        try:
            with part:
                async for chunk in chunks:
                    got += len(chunk)
                    if got > size:
                        raise Refused(413, "bigger than it said")
                    digest.update(chunk)
                    part.write(chunk)
            if got != size or digest.hexdigest() != file_id:
                raise Refused(400, "it didn't arrive whole")
            Path(part.name).replace(self._folder / file_id)
        finally:
            Path(part.name).unlink(missing_ok=True)

    def _make_room(self, size: int) -> None:
        files = sorted(self._folder.iterdir(), key=lambda p: p.stat().st_mtime)
        total = sum(p.stat().st_size for p in files)
        for path in files:
            if total + size <= MAX_TOTAL:
                return
            if path.suffix != ".part":
                total -= path.stat().st_size
                path.unlink(missing_ok=True)

    def clear(self) -> None:
        if self._folder is not None:
            shutil.rmtree(self._folder, ignore_errors=True)
            self._folder = None
