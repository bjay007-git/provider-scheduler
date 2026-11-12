"""Immutable proposed actions, read-only previews, and atomic approval.

All entry points produce the same change set. No interpretation executes writes.
"""

from dataclasses import asdict, dataclass
from datetime import date
import hashlib
import json
import sqlite3
from uuid import uuid4

import db
import command_parser
from scheduling import FULL_DAY, group_assignments


def input_signature(inputs):
    return hashlib.sha256(json.dumps(inputs, sort_keys=True, default=str).encode()).hexdigest()


@dataclass(frozen=True)
class Assignment:
    action: str
    provider_id: int | None
    location_id: int | None
    entry_date: str
    session: str | None
    source: str = "voice"
    before: tuple = ()  # Exact source row snapshots for DELETE/MODIFY.


@dataclass(frozen=True)
class PreviewRow:
    assignment: Assignment
    provider_name: str
    location_name: str
    status: str
    reason: str
    context: tuple = ()


@dataclass(frozen=True)
class ChangeSet:
    batch_id: str
    operation: str
    input_signature: str
    rows: tuple[PreviewRow, ...]
    issues: tuple[str, ...] = ()
    source_kind: str = ""
    source_value: str | int = ""
    source_snapshot: tuple = ()
    practice_id: int = 1

    @property
    def can_approve(self):
        return bool(self.rows) and not self.issues and all(row.status == "valid" for row in self.rows)

    @property
    def payload_hash(self):
        payload = asdict(self)
        payload.pop("batch_id")
        return input_signature(payload)


@dataclass(frozen=True)
class ApprovalResult:
    status: str  # approved | rejected | already_applied | error
    message: str
    results: tuple[db.WriteResult, ...] = ()


def _context(conn, assignment):
    provider = conn.execute("SELECT full_name, practice_id, initials FROM providers WHERE id=?",
                            (assignment.provider_id,)).fetchone()
    location = conn.execute("SELECT name, practice_id, acronym FROM locations WHERE id=?",
                            (assignment.location_id,)).fetchone()
    return (tuple(provider) if provider else (), tuple(location) if location else ())


SNAPSHOT_KEYS = ("id", "provider_id", "location_id", "entry_date", "half_day", "source")


def _snapshot(row):
    return tuple(row[key] for key in SNAPSHOT_KEYS)


def _source_assignment(before):
    if not before:
        raise ValueError("Select exact existing source assignments first.")
    if any(len(row) != len(SNAPSHOT_KEYS) for row in before):
        raise ValueError("Invalid source snapshot.")
    first = before[0]
    halves = {row[4] for row in before}
    if (any(row[1:4] != first[1:4] for row in before) or
            len(halves) != len(before) or not halves <= {"AM", "PM"}):
        raise ValueError("Source rows must identify one logical assignment.")
    return Assignment("ADD", first[1], first[2], first[3], FULL_DAY if len(halves) == 2 else first[4])


def _practice(context, practice_id):
    if not context[0] or not context[1] or context[0][1] != practice_id or context[1][1] != practice_id:
        raise ValueError("Assignment must belong to the active practice.")


def _review(conn, assignments, error="", practice_id=1):
    rows, seen = [], set()
    source_ids = [row[0] for a in assignments for row in a.before if row]
    excluded = frozenset(source_ids)
    for assignment in assignments:
        context = _context(conn, assignment)
        display_context = context
        status, reason = "valid", "Ready for approval."
        try:
            if error:
                raise ValueError(error)
            if assignment.action not in ("ADD", "DELETE", "MODIFY"):
                raise ValueError("Unsupported action.")
            if assignment.action != "ADD":
                original = _source_assignment(assignment.before)
                original_context = _context(conn, original)
                context = (context, original_context)
                _practice(original_context, practice_id)
                _practice(display_context, practice_id)
                for snapshot in assignment.before:
                    current = conn.execute("SELECT * FROM schedule_entries WHERE id=?", (snapshot[0],)).fetchone()
                    if current is None or _snapshot(current) != snapshot:
                        raise ValueError("Source assignment changed or no longer exists. Generate and review a new preview.")
                    if source_ids.count(snapshot[0]) != 1:
                        raise ValueError("The same source record is selected more than once.")
                if assignment.action == "DELETE":
                    if (assignment.provider_id, assignment.location_id, assignment.entry_date, assignment.session) != (
                            original.provider_id, original.location_id, original.entry_date, original.session):
                        raise ValueError("Delete must match the exact selected source.")
                    rows.append(PreviewRow(assignment, display_context[0][0], display_context[1][0], status, reason, context))
                    continue
            elif assignment.before:
                raise ValueError("ADD cannot replace source records.")
            else:
                _practice(display_context, practice_id)
            day = db._validate_assignment(conn, assignment.provider_id, assignment.location_id,
                                          assignment.entry_date, assignment.session)
            keys = {(assignment.provider_id, day.isoformat(), half) for half in db._sessions(assignment.session)}
            conflict = db._booking_conflict(conn, assignment.provider_id, day.isoformat(), assignment.session, excluded)
            if conflict or keys & seen:
                status, reason = "conflict", conflict or "Overlapping assignments within this proposed batch."
            seen.update(keys)
        except ValueError as exc:
            status, reason = "invalid", str(exc)
        rows.append(PreviewRow(assignment, display_context[0][0] if display_context[0] else "Unrecognized provider",
                               display_context[1][0] if display_context[1] else "Unrecognized location", status, reason, context))
    return tuple(rows)


def preview_assignments(assignments, operation, inputs, error="", practice_id=1):
    """Common adapter for current and future command interpreters; no writes."""
    try:
        assignments = tuple(assignments)
        limit = command_parser.assignment_limit()
        if len(assignments) > limit:
            raise ValueError(command_parser.limit_message(limit))
        with db.get_conn() as conn:
            conn.execute("BEGIN")
            rows = _review(conn, tuple(assignments), error, practice_id)
        return ChangeSet(str(uuid4()), operation, input_signature(inputs), rows,
                         () if rows else (error or "No assignments were proposed.",), practice_id=practice_id)
    except (sqlite3.Error, ValueError) as exc:
        message = f"Database error: {exc}" if isinstance(exc, sqlite3.Error) else str(exc)
        return ChangeSet(str(uuid4()), operation, input_signature(inputs), (), (message,))


def preview_add(transcript, providers, locations, inputs, today=None, practice_id=1):
    today = today or date.today()
    parsed = command_parser.parse_command(transcript, providers, locations, reference_date=today)
    if parsed.error:
        return preview_assignments((), "Add schedule", inputs, parsed.error, practice_id)
    source = "recurring" if parsed.recurring else "voice"
    assignments = tuple(Assignment("ADD", provider_id, parsed.location_id, day.isoformat(), session, source)
                        for provider_id in parsed.provider_ids for day, session in parsed.date_sessions)
    return preview_assignments(assignments, "Add schedule", inputs, practice_id=practice_id)


def preview_recurrence(provider_id, location_id, session, weekdays, start, end, inputs):
    """Structured adapter using the same bounds validation as the Stage 1 API."""
    try:
        dates = db._recurrence_dates(weekdays, start, end)
        assignments = [Assignment("ADD", provider_id, location_id, day.isoformat(), session, "recurring")
                       for day in dates]
        return preview_assignments(assignments, "Add schedule", inputs)
    except ValueError as exc:
        return preview_assignments([], "Add schedule", inputs, str(exc))


def _copy_source(conn, kind, value, practice_id=1):
    if kind == "entry":
        row = conn.execute("SELECT entry_date FROM schedule_entries WHERE id=?", (value,)).fetchone()
        if row is None:
            raise ValueError("Source assignment no longer exists.")
        day = row["entry_date"]
    elif kind == "day":
        day = db._real_date(value).isoformat()
    else:
        raise ValueError("Unsupported copy source.")
    rows = [dict(row) for row in conn.execute(
        "SELECT se.* FROM schedule_entries se JOIN providers p ON p.id=se.provider_id "
        "JOIN locations l ON l.id=se.location_id WHERE se.entry_date=? "
        "AND p.practice_id=? AND l.practice_id=? ORDER BY se.id", (day, practice_id, practice_id))]
    assignments = group_assignments(rows)
    if kind == "entry":
        assignments = [a for a in assignments if value in a["entry_ids"]]
        ids = {i for a in assignments for i in a["entry_ids"]}
        rows = [row for row in rows if row["id"] in ids]
    snapshot = tuple(tuple(row[key] for key in ("id", "provider_id", "location_id", "entry_date", "half_day", "source"))
                     for row in rows)
    return assignments, snapshot


def preview_copy(kind, value, targets, inputs):
    operation = "Copy day" if kind == "day" else "Copy assignment"
    value = value.isoformat() if type(value) is date else value
    try:
        limit = command_parser.assignment_limit()
        with db.get_conn() as conn:
            conn.execute("BEGIN")
            source, snapshot = _copy_source(conn, kind, value)
            assignments = []
            for target in targets:
                for a in source:
                    assignments.append(Assignment("ADD", a["provider_id"], a["location_id"],
                                                  target.isoformat() if type(target) is date else target, a["half_day"], "copy"))
                    if len(assignments) > limit:
                        raise ValueError(command_parser.limit_message(limit))
            rows = _review(conn, assignments)
        return ChangeSet(str(uuid4()), operation, input_signature(inputs), rows,
                         () if rows else ("No source assignments or target dates to copy.",), kind, value, snapshot)
    except (ValueError, sqlite3.Error) as exc:
        return ChangeSet(str(uuid4()), operation, input_signature(inputs), (), (str(exc),))


def preview_table(change_set):
    table = [{"Action": row.assignment.action, "Provider": row.provider_name, "Location": row.location_name,
             "Date": _preview_date(row.assignment.entry_date),
             "Session": "Full day" if row.assignment.session == FULL_DAY else (row.assignment.session or "Unrecognized session"),
             "Validation status": f"{row.status.capitalize()}: {row.reason}"} for row in change_set.rows]
    if any(row.assignment.before for row in change_set.rows):
        for item, row in zip(table, change_set.rows):
            a = row.assignment
            try:
                original = _source_assignment(a.before) if a.before else None
            except ValueError:
                original = None
            nested = bool(row.context and row.context[0] and isinstance(row.context[0][0], tuple))
            before_context = row.context[1] if nested else ((), ())
            item["Before"] = _describe(original, before_context) if original else "None"
            item["After"] = "Deleted" if a.action == "DELETE" else _describe(a, (row.context[0] if nested else row.context))
    return table


def _describe(assignment, context):
    session = "Full day" if assignment.session == FULL_DAY else assignment.session
    provider = context[0][0] if context[0] else "Unrecognized provider"
    location = context[1][0] if context[1] else "Unrecognized location"
    return f"{provider} | {location} | {_preview_date(assignment.entry_date)} | {session}"


def _preview_date(value):
    try:
        day = date.fromisoformat(value)
        return f"{day:%B %d}, {day.year:04d}"
    except (ValueError, TypeError):
        return value or "Unrecognized date"


def _blocked_results(rows):
    return tuple(db.WriteResult(row.assignment.entry_date,
                                row.status if row.status in ("invalid", "conflict") else "invalid",
                                row.reason if row.status != "valid" else "Batch not saved because another assignment failed review.",
                                row.assignment.provider_id, row.assignment.session) for row in rows)


def approve(change_set, current_inputs):
    """Revalidate and insert the exact reviewed batch under a single write lock."""
    if change_set.input_signature != input_signature(current_inputs):
        return ApprovalResult("rejected", "Inputs changed. Generate and review a new preview.")
    if not change_set.can_approve:
        return ApprovalResult("rejected", "Resolve all preview issues and generate a new preview.",
                              _blocked_results(change_set.rows))
    try:
        with db.get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            receipt = conn.execute("SELECT payload_hash FROM approved_batches WHERE batch_id=?",
                                   (change_set.batch_id,)).fetchone()
            if receipt:
                if receipt["payload_hash"] == change_set.payload_hash:
                    return ApprovalResult("already_applied", "This batch was already approved; nothing was added again.")
                return ApprovalResult("rejected", "Batch identity changed. Generate a new preview.")
            limit = command_parser.assignment_limit()
            if len(change_set.rows) > limit:
                return ApprovalResult("rejected", command_parser.limit_message(limit) + " Generate a new preview.")
            if change_set.source_kind:
                try:
                    _, current_source = _copy_source(conn, change_set.source_kind, change_set.source_value, change_set.practice_id)
                except ValueError:
                    current_source = None
                if current_source != change_set.source_snapshot:
                    return ApprovalResult("rejected", "Copy source changed. Nothing saved; generate and review a new preview.")
            assignments = tuple(row.assignment for row in change_set.rows)
            rows = _review(conn, assignments, practice_id=change_set.practice_id)
            if any(row.status != "valid" for row in rows):
                return ApprovalResult("rejected", "Validation changed. Nothing saved; generate and review a new preview.",
                                      _blocked_results(rows))
            if any(old.context != new.context for old, new in zip(change_set.rows, rows)):
                return ApprovalResult("rejected", "Provider or location details changed. Nothing saved; review again.")
            # Remove all frozen sources before writing any destinations, so valid
            # swaps are checked against and applied to the proposed final state.
            for assignment in assignments:
                for before in assignment.before:
                    conn.execute("DELETE FROM schedule_entries WHERE id=?", (before[0],))
            for assignment in assignments:
                if assignment.action != "DELETE":
                    db._insert_assignment(conn, assignment.provider_id, assignment.location_id,
                                          assignment.entry_date, assignment.session, assignment.source)
            conn.execute("INSERT INTO approved_batches (batch_id, payload_hash) VALUES (?,?)",
                         (change_set.batch_id, change_set.payload_hash))
            for position, assignment in enumerate(assignments):
                after = []
                if assignment.action != "DELETE":
                    after = [_snapshot(r) for r in conn.execute(
                        "SELECT * FROM schedule_entries WHERE provider_id=? AND entry_date=? ORDER BY id",
                        (assignment.provider_id, assignment.entry_date)) if r["half_day"] in db._sessions(assignment.session)]
                conn.execute("INSERT INTO approved_actions (batch_id,position,action,before_json,after_json) VALUES (?,?,?,?,?)",
                             (change_set.batch_id, position, assignment.action,
                              json.dumps([dict(zip(SNAPSHOT_KEYS, r)) for r in assignment.before]),
                              json.dumps([dict(zip(SNAPSHOT_KEYS, r)) for r in after])))
        return ApprovalResult("approved", "Approved batch saved.", tuple(
            db.WriteResult(a.entry_date, {"ADD": "added", "DELETE": "deleted", "MODIFY": "modified"}[a.action],
                           f"Assignment {a.action.lower()} saved.", a.provider_id, a.session) for a in assignments))
    except sqlite3.Error as exc:
        return ApprovalResult("error", "Nothing saved. Generate and review a new preview.", tuple(
            db.WriteResult(row.assignment.entry_date, "error", f"Database error: {exc}",
                           row.assignment.provider_id, row.assignment.session) for row in change_set.rows))
    except ValueError as exc:
        return ApprovalResult("rejected", f"Nothing saved: {exc}. Generate and review a new preview.")
