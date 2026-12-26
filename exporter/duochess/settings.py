"""Paths, credentials and the shared Duolingo mapping config.

Credentials come only from the environment (optionally loaded from a
git-ignored ``.env``). They are never written to disk or logged.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping as MappingT, MutableMapping

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "data"
DEFAULT_MAPPING_PATH = REPO_ROOT / "config" / "duolingo.json"
DEFAULT_DOTENV_PATH = REPO_ROOT / ".env"

VALID_RESULTS = frozenset({"1-0", "0-1", "1/2-1/2"})

_USER_ID_RE = re.compile(r"^\d{1,20}$")


class ConfigError(Exception):
    """Missing or malformed configuration (credentials, mapping file)."""


# --------------------------------------------------------------------------
# .env loading
# --------------------------------------------------------------------------


def load_dotenv(path: Path, environ: MutableMapping[str, str] | None = None) -> list[str]:
    """Load ``KEY=VALUE`` lines from *path* into *environ*.

    Variables already set in the environment win over the file. Blank values
    are ignored so that an unfilled copy of .env.example is harmless.
    Returns the names that were set.
    """
    if environ is None:
        environ = os.environ
    if not path.is_file():
        return []
    loaded = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if not key or not value or key in environ:
            continue
        environ[key] = value
        loaded.append(key)
    return loaded


# --------------------------------------------------------------------------
# Credentials
# --------------------------------------------------------------------------


def user_id_from_jwt(token: str) -> str | None:
    """Return the ``sub`` claim of a JWT if it is a numeric user id.

    The signature is not checked: the token is only being read here, and
    Duolingo itself is the party that validates it.
    """
    parts = token.split(".")
    if len(parts) != 3:
        return None
    payload_b64 = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    sub = payload.get("sub")
    if isinstance(sub, bool):
        return None
    if isinstance(sub, int) or (isinstance(sub, str) and _USER_ID_RE.match(sub)):
        return str(sub)
    return None


@dataclass(frozen=True)
class Credentials:
    user_id: str
    user_id_source: str
    jwt: str | None = field(default=None, repr=False)
    cookie: str | None = field(default=None, repr=False)

    def headers(self) -> dict[str, str]:
        """HTTP headers that carry the session. Never log the result."""
        headers: dict[str, str] = {}
        cookie_parts = []
        if self.cookie:
            cookie_parts.append(self.cookie.strip().rstrip(";"))
        if self.jwt:
            headers["Authorization"] = f"Bearer {self.jwt}"
            if not (self.cookie and "jwt_token=" in self.cookie):
                cookie_parts.append(f"jwt_token={self.jwt}")
        if cookie_parts:
            headers["Cookie"] = "; ".join(cookie_parts)
        return headers


def credentials_from_env(
    environ: MappingT[str, str] | None = None,
    user_id_override: str | None = None,
) -> Credentials:
    if environ is None:
        environ = os.environ
    jwt = (environ.get("DUOLINGO_JWT") or "").strip() or None
    cookie = (environ.get("DUOLINGO_COOKIE") or "").strip() or None
    if not jwt and not cookie:
        raise ConfigError(
            "No credentials: set DUOLINGO_JWT (value of the jwt_token cookie) or "
            "DUOLINGO_COOKIE (full Cookie header) in the environment or in .env. "
            "See .env.example."
        )

    if user_id_override:
        user_id, source = user_id_override.strip(), "--user-id"
    elif (environ.get("DUOLINGO_USER_ID") or "").strip():
        user_id, source = environ["DUOLINGO_USER_ID"].strip(), "DUOLINGO_USER_ID"
    else:
        derived = user_id_from_jwt(jwt) if jwt else None
        if derived is None:
            raise ConfigError(
                "No user id: set DUOLINGO_USER_ID (or pass --user-id). It could not be "
                "derived from DUOLINGO_JWT."
            )
        user_id, source = derived, "sub claim of DUOLINGO_JWT"

    if not _USER_ID_RE.match(user_id):
        raise ConfigError(f"User id from {source} is not numeric.")
    return Credentials(user_id=user_id, user_id_source=source, jwt=jwt, cookie=cookie)


# --------------------------------------------------------------------------
# Mapping config (config/duolingo.json)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Mapping:
    outcome_map: dict[str, str]
    outcome_verified: bool
    player_colors: tuple[str, ...]
    in_progress_statuses: tuple[str, ...]
    timestamp_fields: tuple[str, ...]


def load_move_labels(path: Path = REPO_ROOT / "config" / "move_labels.json") -> dict:
    """How moves are labelled; the analysis applies the rules, everything else only needs the names."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_mapping(path: Path = DEFAULT_MAPPING_PATH) -> Mapping:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        outcome = raw["outcome_to_result"]
        outcome_map = dict(outcome["map"])
        mapping = Mapping(
            outcome_map=outcome_map,
            outcome_verified=bool(outcome["verified"]),
            player_colors=tuple(raw["player_colors"]),
            in_progress_statuses=tuple(raw.get("in_progress_statuses", [])),
            timestamp_fields=tuple(raw.get("timestamp_fields", [])),
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ConfigError(f"Cannot read mapping config {path}: {exc}") from exc

    bad = {k: v for k, v in outcome_map.items() if v not in VALID_RESULTS}
    if bad:
        raise ConfigError(f"{path}: outcome_to_result.map has invalid PGN results: {bad}")
    return mapping
