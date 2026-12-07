"""On-disk layout of exported data.

data/
  raw/{matchId}.json          one envelope per finished match (see below)
  history/{utc-stamp}.json    verbatim match-list response of each export run
  invalid/{matchId}.json      a detail that failed schema checks, kept for inspection

Envelope (``envelope_version`` 1)::

    {"envelope_version": 1, "matchId": "...", "fetchedAt": "2026-...Z",
     "summary": <verbatim entry of matchHistory>, "detail": <verbatim detail body>}

The match list is the only source of some fields (e.g. ``opponentName``),
so its entry is stored next to the detail rather than thrown away.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

ENVELOPE_VERSION = 1
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,127}$")


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def atomic_write_text(path: Path, text: str) -> None:
    """Write via a temp file + rename, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, obj: Any) -> None:
    atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=1) + "\n")


def file_stem_for(match_id: str) -> str:
    """Filesystem-safe, collision-free name for a match id.

    Safe ids are kept as-is. Anything else is hex-encoded behind a '~', a
    character safe ids cannot start with, so two ids never share a file.
    """
    if _SAFE_ID_RE.match(match_id):
        return match_id
    return "~" + match_id.encode("utf-8").hex()


class RawStore:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.raw_dir = self.data_dir / "raw"
        self.history_dir = self.data_dir / "history"
        self.invalid_dir = self.data_dir / "invalid"

    def path_for(self, match_id: str) -> Path:
        return self.raw_dir / f"{file_stem_for(match_id)}.json"

    def has(self, match_id: str) -> bool:
        return self.path_for(match_id).is_file()

    def write_match(self, match_id: str, summary: Any, detail: Any, fetched_at: datetime) -> Path:
        path = self.path_for(match_id)
        atomic_write_json(
            path,
            {
                "envelope_version": ENVELOPE_VERSION,
                "matchId": match_id,
                "fetchedAt": iso_z(fetched_at),
                "summary": summary,
                "detail": detail,
            },
        )
        return path

    def write_history_snapshot(self, payload: Any, fetched_at: datetime) -> Path:
        path = self.history_dir / f"{fetched_at.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}.json"
        atomic_write_json(path, payload)
        return path

    def write_invalid(self, match_id: str, payload: Any, problems: list[str]) -> Path:
        path = self.invalid_dir / f"{file_stem_for(match_id)}.json"
        atomic_write_json(path, {"matchId": match_id, "problems": problems, "detail": payload})
        return path

    def latest_history_snapshot(self) -> Path | None:
        snapshots = sorted(self.history_dir.glob("*.json"))
        return snapshots[-1] if snapshots else None

    def iter_envelopes(self) -> Iterator[tuple[Path, dict]]:
        for path in sorted(self.raw_dir.glob("*.json")):
            with path.open(encoding="utf-8") as fh:
                envelope = json.load(fh)
            if not isinstance(envelope, dict) or envelope.get("envelope_version") != ENVELOPE_VERSION:
                raise ValueError(f"{path}: not a version-{ENVELOPE_VERSION} match envelope")
            yield path, envelope
