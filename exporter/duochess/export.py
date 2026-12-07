"""Fetch the match list, then every finished match not yet on disk."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from .client import DuolingoClient, NotFoundError
from .schema import SchemaError, is_in_progress, match_id_of, validate_match_detail, validate_match_list
from .settings import Mapping
from .store import RawStore, utc_now


@dataclass
class ExportReport:
    listed: int = 0
    already_present: int = 0
    fetched: int = 0
    in_progress: list[str] = field(default_factory=list)
    not_found: list[str] = field(default_factory=list)
    duplicate_ids: int = 0
    possibly_truncated: bool = False
    extra_list_keys: list[str] = field(default_factory=list)
    pagination_hints: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            f"matches listed:      {self.listed}",
            f"already on disk:     {self.already_present}",
            f"fetched and saved:   {self.fetched}",
            f"in progress (later): {len(self.in_progress)}",
            f"listed but 404:      {len(self.not_found)}",
        ]
        if self.duplicate_ids:
            lines.append(f"duplicate ids in the list (ignored): {self.duplicate_ids}")
        if self.not_found:
            lines.append("  404 ids: " + ", ".join(self.not_found[:20]))
        if self.extra_list_keys:
            lines.append(f"other top-level keys in the list response: {self.extra_list_keys}")
        if self.possibly_truncated:
            lines.append(
                "WARNING: the list returned exactly matchesLimit entries; older matches may be "
                "missing. Re-run with a larger --limit."
            )
        if self.pagination_hints:
            lines.append(
                f"WARNING: the list response looks paginated ({'; '.join(self.pagination_hints)}). "
                "Older matches may be missing: inspect the newest file in data/history/ and report it."
            )
        return "\n".join(lines)


_PAGINATION_KEY_RE = re.compile(r"pagination|token|cursor|next|more|page|offset|before|after|total|count", re.I)


def pagination_hints(payload: dict, listed: int) -> list[str]:
    """Signs that one match-list request did not return the whole history."""
    hints = []
    for key, value in payload.items():
        if key == "matchHistory" or not _PAGINATION_KEY_RE.search(key):
            continue
        if isinstance(value, bool):
            if value:
                hints.append(f"{key}=true")
        elif isinstance(value, (int, float)):
            if value > listed:
                hints.append(f"{key}={value} > {listed} listed")
        elif value not in (None, "", [], {}):
            hints.append(f"{key} is set")
    # Duolingo also sends the player's overall record; more games there than listed
    # means the list is incomplete.
    record = payload.get("record")
    if isinstance(record, dict):
        counts = [record.get(k) for k in ("wins", "draws", "losses")]
        if all(isinstance(c, int) and not isinstance(c, bool) for c in counts) and sum(counts) > listed:
            hints.append(f"record has {sum(counts)} games > {listed} listed")
    return hints


def run_export(
    client: DuolingoClient,
    store: RawStore,
    mapping: Mapping,
    *,
    limit: int = 10000,
    max_new: int | None = None,
    log: Callable[[str], None] = print,
) -> ExportReport:
    """Export all finished matches that are not on disk yet.

    Raises AuthError if the API rejects the credentials and SchemaError (after
    saving the offending payload under data/invalid/) if a response does not
    match the expected schema. Matches saved before the error stay on disk, so
    a rerun resumes where this one stopped.
    """
    report = ExportReport()

    listed_at = utc_now()
    payload = client.match_list(limit)
    entries = validate_match_list(payload)
    snapshot = store.write_history_snapshot(payload, listed_at)
    report.listed = len(entries)
    report.possibly_truncated = len(entries) >= limit
    report.extra_list_keys = sorted(k for k in payload if k != "matchHistory")
    report.pagination_hints = pagination_hints(payload, len(entries))
    for hint in report.pagination_hints:
        log(f"WARNING: possible pagination in the match list: {hint}")
    log(f"Match list: {len(entries)} matches (snapshot {snapshot.name})")

    seen: set[str] = set()
    todo: list[tuple[str, dict]] = []
    for entry in entries:
        match_id = match_id_of(entry)
        if match_id in seen:
            report.duplicate_ids += 1
            continue
        seen.add(match_id)
        if store.has(match_id):
            report.already_present += 1
        else:
            todo.append((match_id, entry))

    if max_new is not None:
        todo = todo[:max_new]
    log(f"{report.already_present} already on disk; fetching {len(todo)} (about 1 request/s)")

    for n, (match_id, summary) in enumerate(todo, start=1):
        try:
            detail = client.match_detail(match_id)
        except NotFoundError:
            report.not_found.append(match_id)
            log(f"[{n}/{len(todo)}] {match_id}: 404, skipped")
            continue
        fetched_at = utc_now()

        problems = validate_match_detail(detail, match_id, mapping)
        if problems:
            path = store.write_invalid(match_id, detail, problems)
            raise SchemaError(f"Match {match_id} (payload saved to {path})", problems)

        if is_in_progress(detail, mapping):
            report.in_progress.append(match_id)
            log(f"[{n}/{len(todo)}] {match_id}: still in progress, not saved")
            continue

        store.write_match(match_id, summary, detail, fetched_at)
        report.fetched += 1
        log(f"[{n}/{len(todo)}] {match_id}: saved")

    return report
