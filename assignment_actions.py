"""Read-only source selection and conservative DELETE/MOVE command adapters."""

from datetime import date
import re
import sqlite3

import changes
import command_parser as parser
import db
from scheduling import FULL_DAY, group_assignments


def find_assignments(start, end, provider_id=None, location_id=None, session=None, practice_id=1):
    """Return logical matches, filtering halves before full-day grouping."""
    start, end = db._real_date(start), db._real_date(end)
    if start > end:
        raise ValueError("Date range is reversed.")
    if session not in (None, 'AM', 'PM'):
        raise ValueError("Source session must be AM, PM, or all matching sessions.")
    sql = ("SELECT se.*, p.full_name AS provider_name, p.initials AS provider_initials, "
           "l.name AS location_name, l.acronym AS location_acronym FROM schedule_entries se "
           "JOIN providers p ON p.id=se.provider_id JOIN locations l ON l.id=se.location_id "
           "WHERE p.practice_id=? AND l.practice_id=? AND se.entry_date>=? AND se.entry_date<=?")
    params = [practice_id, practice_id, start.isoformat(), end.isoformat()]
    with db.get_conn() as conn:
        for table, value, column in [('providers', provider_id, 'provider_id'), ('locations', location_id, 'location_id')]:
            if value is not None:
                if type(value) is not int or not conn.execute(
                        f'SELECT 1 FROM {table} WHERE id=? AND practice_id=?', (value, practice_id)).fetchone():
                    raise ValueError("Source filter must belong to the active practice.")
                sql += f' AND se.{column}=?'
                params.append(value)
        if session:
            sql += ' AND se.half_day=?'
            params.append(session)
        limit = parser.assignment_limit()
        # At most two physical rows per logical assignment. Never offer a
        # truncated selection when the complete result exceeds the limit.
        params.append(2 * limit + 1)
        rows = [dict(r) for r in conn.execute(sql + ' ORDER BY se.entry_date,se.id LIMIT ?', params)]
    result = group_assignments(rows)
    if len(result) > limit:
        raise ValueError(parser.limit_message(limit))
    return result


def preview_existing(action, source_ids, replacements, inputs, practice_id=1):
    """Freeze explicitly selected rows; unspecified destination fields stay put."""
    operation = 'Delete assignments' if action == 'DELETE' else 'Modify assignments'
    try:
        if action not in ('DELETE', 'MODIFY'):
            raise ValueError('Unsupported action.')
        if set(replacements) - {'provider_id', 'location_id', 'entry_date', 'session'}:
            raise ValueError('Unsupported modification field.')
        if action == 'DELETE' and replacements:
            raise ValueError('DELETE cannot contain destination changes.')
        if not source_ids:
            raise ValueError('No matching assignments selected. Nothing will change.')
        if any(type(i) is not int for i in source_ids):
            raise ValueError('Source IDs must be integers.')
        ids = sorted(set(source_ids))
        if len(ids) > 2 * parser.assignment_limit():
            raise ValueError(parser.limit_message(parser.assignment_limit()))
        with db.get_conn() as conn:
            conn.execute('BEGIN')
            rows = []
            for source_id in ids:
                row = conn.execute('SELECT * FROM schedule_entries WHERE id=?', (source_id,)).fetchone()
                if row is None:
                    raise ValueError('Source assignment changed or no longer exists. Select sources again.')
                rows.append(dict(row))
            proposals = []
            for original in group_assignments(rows):
                before = tuple(changes._snapshot(r) for r in rows if r['id'] in original['entry_ids'])
                current = dict(provider_id=original['provider_id'], location_id=original['location_id'],
                               entry_date=original['entry_date'], session=original['half_day'])
                destination = {key: replacements.get(key) if replacements.get(key) is not None else value
                               for key, value in current.items()}
                if type(destination['entry_date']) is date:
                    destination['entry_date'] = destination['entry_date'].isoformat()
                if action == 'MODIFY' and destination == current:
                    raise ValueError('No changed fields for a selected assignment. Choose a change or deselect it.')
                proposals.append(changes.Assignment(action, **destination, source='modify', before=before))
        return changes.preview_assignments(proposals, operation, inputs, practice_id=practice_id)
    except (ValueError, sqlite3.Error) as exc:
        return changes.preview_assignments((), operation, inputs, str(exc), practice_id=practice_id)


def _absolute_filter(text):
    # Destructive commands deliberately require calendar dates, not implicit
    # month defaults or relative/recurring scopes. Reuse the exact date grammar.
    if re.search(r'\b(?:add|delete|move|modify|remove|schedule|book|assign|cancel|reschedule)\b', text, re.I):
        raise ValueError('Use one action per command; embedded action clauses are unsupported.')
    if not (parser.ISO_PATTERN.search(text) or parser.US_PATTERN.search(text) or
            parser.WRITTEN_PATTERN.search(text) or parser.DAY_FIRST_PATTERN.search(text)):
        raise ValueError('DELETE and MOVE require explicit calendar dates or an inclusive date range.')
    if re.search(r'\b(?:today|tomorrow|yesterday|next|rest|every|each|weekdays?)\b', text, re.I):
        raise ValueError('Relative and recurring destructive commands are unsupported. Use explicit dates.')


def preview_command(transcript, providers, locations, inputs, today=None, practice_id=1):
    """Dispatch actions explicitly; unsupported actions never fall through to ADD."""
    text = transcript.strip()
    if re.match(r'^(?:please\s+)?(?:modify|remove|change|reschedule|copy|duplicate|cancel)\b', text, re.I):
        return changes.preview_assignments((), 'Unsupported command', inputs,
            'Unsupported command. Use DELETE with explicit source filters, MOVE for one location change, '
            'or the structured controls for other modifications.', practice_id)
    match = re.match(r'^(delete|move)\b\s*(.*)$', text, re.I)
    if not match:
        # The ADD grammar rejects MODIFY/REMOVE/CHANGE/COPY and unknown prefixes.
        return changes.preview_add(text, providers, locations, inputs, today=today, practice_id=practice_id)
    action, body = match[1].upper(), match[2]
    operation = 'Delete assignments' if action == 'DELETE' else 'Modify assignments'
    try:
        destination = None
        if action == 'MOVE':
            move = re.fullmatch(r'(.+?)\s+from\s+(.+?)\s+to\s+(.+?)\s+(on|from|between)\s+(.+)', body, re.I)
            if not move:
                raise ValueError("Use 'Move provider from source location to destination location on explicit date [session]'.")
            provider, source, target, connector, temporal = move.groups()
            source_id = parser._resolve(source, locations, parser._location_aliases, 'name', 'location')
            destination = parser._resolve(target, locations, parser._location_aliases, 'name', 'destination location')
            # Use the resolved official source acronym, avoiding alias guesses.
            source_name = next(l['acronym'] for l in locations if l['id'] == source_id)
            body = f'{provider} at {source_name} {connector} {temporal}'
        _absolute_filter(body)
        parsed = parser.parse_command(body, providers, locations, today or date.today())
        if parsed.error:
            raise ValueError(parsed.error)
        if action == 'MOVE' and (len(parsed.provider_ids) != 1 or len(parsed.dates) != 1 or len(parsed.date_sessions) != 1):
            raise ValueError('MOVE must identify one provider, one explicit date and one session pattern. Select bulk modifications in the controls.')
        source_ids = set()
        for provider_id in parsed.provider_ids:
            for day, session in parsed.date_sessions:
                matches = find_assignments(day, day, provider_id, parsed.location_id,
                                           None if session == FULL_DAY else session, practice_id)
                source_ids.update(i for row in matches for i in row['entry_ids'])
        proposal = preview_existing('DELETE' if action == 'DELETE' else 'MODIFY', sorted(source_ids),
                                    {} if action == 'DELETE' else {'location_id': destination}, inputs, practice_id)
        if action == 'MOVE' and len(proposal.rows) > 1:
            raise ValueError('MOVE matches multiple assignments. Select exact sources in the modification controls.')
        allowed = {(p, parsed.location_id, d.isoformat(), s) for p in parsed.provider_ids
                   for d, session in parsed.date_sessions for s in db._sessions(session)}
        if any(snapshot[1:5] not in allowed for row in proposal.rows for snapshot in row.assignment.before):
            raise ValueError('Source filters changed during interpretation. Generate a new preview.')
        return proposal
    except (ValueError, sqlite3.Error) as exc:
        return changes.preview_assignments((), operation, inputs, str(exc), practice_id=practice_id)
