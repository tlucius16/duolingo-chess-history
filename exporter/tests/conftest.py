from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from duochess.settings import DEFAULT_MAPPING_PATH, REPO_ROOT, load_mapping
from duochess.store import RawStore

TESTDATA = REPO_ROOT / "testdata"


@pytest.fixture(scope="session")
def games() -> dict:
    """Synthetic games from testdata/synthetic_games.json (uci, san, fens, ...)."""
    return json.loads((TESTDATA / "synthetic_games.json").read_text(encoding="utf-8"))


@pytest.fixture
def mapping():
    return load_mapping(DEFAULT_MAPPING_PATH)


@pytest.fixture
def store(tmp_path: Path) -> RawStore:
    return RawStore(tmp_path / "data")


@pytest.fixture
def synthetic_store(tmp_path: Path) -> RawStore:
    """A store pre-filled with the synthetic envelopes in testdata/raw/."""
    data = tmp_path / "data"
    shutil.copytree(TESTDATA / "raw", data / "raw")
    return RawStore(data)


def make_detail(match_id: str, moves: list[str], *, color: str = "white", outcome="white", **extra) -> dict:
    return {"match": {"id": match_id, "playerColor": color, "moveHistory": moves, "outcome": outcome, **extra}}


def make_envelope(match_id: str, moves: list[str], *, summary: dict | None = None, **detail_kw) -> dict:
    return {
        "envelope_version": 1,
        "matchId": match_id,
        "fetchedAt": "2026-12-06T00:00:00Z",
        "summary": {"matchId": match_id, **(summary or {})},
        "detail": make_detail(match_id, moves, **detail_kw),
    }
