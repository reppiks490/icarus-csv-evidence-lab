"""Fail-closed point-in-time decision frames.

`audit.py` answers "do these bytes parse as a CSV". It deliberately has no
as-of notion, so it cannot answer "what could a decision have known". This
module answers only that narrower question, and it refuses rather than guesses:

* every row needs an explicit availability instant, never inferred from the
  bar timestamp and never defaulted;
* rows whose availability is after the decision instant are excluded from the
  frame, so editing later rows cannot move a historical decision hash;
* source identity, asset, timezone, schema version and revision basis must be
  declared by the caller, because they cannot be proven from the file;
* any missing, malformed, naive or contradictory input yields
  ``eligible=False`` and ``decision_sha256=None``.

A clean frame is structural evidence for one decision instant. It is not source
approval, point-in-time verification of the provider, or market evidence.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

DECLARED_METADATA = ("source_id", "asset", "timezone", "schema_version", "revision")
DEFAULT_VALUE_COLUMNS = ("open", "high", "low", "close")
AUTHORITY = "research_only"


def _instant(raw: object) -> datetime | None:
    if not isinstance(raw, str):
        return None
    value = raw.strip()
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _revision(raw: object) -> int | None:
    if not isinstance(raw, str):
        return None
    try:
        parsed = Decimal(raw.strip())
    except (InvalidOperation, AttributeError):
        return None
    if not parsed.is_finite() or parsed < 0 or parsed != parsed.to_integral_value():
        return None
    return int(parsed)


def _number(raw: object) -> Decimal | None:
    if not isinstance(raw, str):
        return None
    try:
        parsed = Decimal(raw.strip())
    except (InvalidOperation, AttributeError):
        return None
    return parsed if parsed.is_finite() else None


def _canonical(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _metadata_defects(metadata: object) -> list[str]:
    if not isinstance(metadata, dict):
        return ["declared_metadata_missing"]
    reasons: list[str] = []
    for field in DECLARED_METADATA:
        value = metadata.get(field)
        if not isinstance(value, str) or not value.strip():
            reasons.append(f"declared_metadata_missing:{field}")
    return reasons


def decision_frame(
    path: str | Path,
    *,
    as_of: str | datetime,
    metadata: dict | None,
    delimiter: str = ",",
    time_column: str = "time",
    available_column: str = "available_at",
    revision_column: str = "revision",
    value_columns: tuple[str, ...] = DEFAULT_VALUE_COLUMNS,
) -> dict:
    """Return the fail-closed frame a decision at ``as_of`` could have observed.

    The frame hash binds the declared source identity and every included row
    (event time, availability time, revision and values). Excluded later rows do
    not enter the hash, which is what makes a historical decision hash invariant
    under future-row poisoning and later revisions.
    """
    decision_at = _instant(as_of) if isinstance(as_of, str) else as_of
    reasons: list[str] = []
    if not isinstance(decision_at, datetime) or decision_at.tzinfo is None:
        raise ValueError("as_of must be a timezone-aware instant")

    source = Path(path).resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    if delimiter not in (",", ";", "\t"):
        raise ValueError("delimiter must be comma, semicolon, or tab")
    if not value_columns or len(set(value_columns)) != len(value_columns):
        raise ValueError("distinct value columns required")

    raw = source.read_bytes()
    result = {
        "schema_version": 1,
        "purpose": "point_in_time_decision_frame_only_not_source_approval",
        "authority": AUTHORITY,
        "execution_authorized": False,
        "coverage_claim_allowed": False,
        "as_of": decision_at.isoformat(),
        "raw_sha256": hashlib.sha256(raw).hexdigest(),
        "declared_metadata": dict(metadata) if isinstance(metadata, dict) else None,
        "included_rows": 0,
        "excluded_future_rows": 0,
        "decision_sha256": None,
        "eligible": False,
        "reasons": reasons,
    }

    reasons.extend(_metadata_defects(metadata))

    try:
        text = raw.decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True))
    except (UnicodeDecodeError, csv.Error):
        reasons.append("csv_unreadable")
        result["reasons"] = reasons
        return result

    if not rows:
        reasons.append("empty_file")
        result["reasons"] = reasons
        return result

    header = rows[0]
    names = [" ".join(cell.strip().casefold().split()) for cell in header]
    if len(set(names)) != len(names):
        reasons.append("duplicate_header")
    required = (time_column, available_column, revision_column) + tuple(value_columns)
    missing = [name for name in required if name not in names]
    if missing:
        reasons.append("missing_columns:" + ",".join(missing))
        result["reasons"] = reasons
        return result

    index = {name: position for position, name in enumerate(names)}
    frame: list[list] = []
    seen: set[tuple[str, int]] = set()
    for line, row in enumerate(rows[1:], start=2):
        if len(row) != len(header):
            reasons.append(f"ragged_row:{line}")
            continue
        event_at = _instant(row[index[time_column]])
        available_at = _instant(row[index[available_column]])
        revision = _revision(row[index[revision_column]])
        if event_at is None:
            reasons.append(f"invalid_event_time:{line}")
            continue
        if available_at is None:
            # Naive instants are not a lesser form of available; they are unusable.
            reasons.append(f"invalid_or_naive_availability:{line}")
            continue
        if revision is None:
            reasons.append(f"invalid_revision:{line}")
            continue
        if available_at < event_at:
            reasons.append(f"availability_precedes_event_time:{line}")
            continue
        if available_at > decision_at:
            result["excluded_future_rows"] += 1
            continue
        values = [_number(row[index[name]]) for name in value_columns]
        if any(value is None for value in values):
            reasons.append(f"invalid_value:{line}")
            continue
        key = (event_at.isoformat(), revision)
        if key in seen:
            reasons.append(f"duplicate_revision:{line}")
            continue
        seen.add(key)
        frame.append([event_at.isoformat(), available_at.isoformat(), revision,
                      [str(value) for value in values]])

    frame.sort(key=lambda item: (item[0], item[2]))
    if not frame:
        reasons.append("no_rows_available_at_decision_time")

    result["included_rows"] = len(frame)
    result["reasons"] = reasons
    if reasons:
        # Fail closed: a partial frame never becomes a decision identity.
        return result

    declared = {field: metadata[field].strip() for field in DECLARED_METADATA}
    result["decision_sha256"] = hashlib.sha256(_canonical({
        "schema_version": 1,
        "as_of": decision_at.isoformat(),
        "declared_metadata": declared,
        "value_columns": list(value_columns),
        "rows": frame,
    }).encode("utf-8")).hexdigest()
    result["eligible"] = True
    return result
