"""DELETE/MODIFY source snapshots, final-state validation and atomic auditing."""

from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import assignment_actions as actions
import changes
import db
from scheduling import FULL_DAY


class ActionsCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db_patch = patch.object(db, 'DB_PATH', str(Path(temp.name) / 'stage4.sqlite3'))
        db_patch.start()
        self.addCleanup(db_patch.stop)
        db.init_db()
        db.seed_mock_data()
        self.inputs = {'source': 'stage4'}

    def rows(self, table='schedule_entries'):
        with db.get_conn() as conn:
            return [dict(r) for r in conn.execute(f'SELECT * FROM {table} ORDER BY rowid')]

    def add(self, provider=1, location=1, day='2027-01-06', session=FULL_DAY):
        result = db.add_entry(provider, location, day, session)
        self.assertEqual(result.status, 'added', result.message)
        return [r['id'] for r in self.rows() if r['provider_id'] == provider and r['entry_date'] == day
                and r['half_day'] in db._sessions(session)]

    def command(self, text):
        return actions.preview_command(text, db.get_providers(), db.get_locations(), self.inputs,
                                       today=date(2026, 11, 13))

    def preview(self, ids, replacements=None, action='MODIFY'):
        return actions.preview_existing(action, ids, replacements or {}, self.inputs)

    def approve(self, proposal):
        self.assertTrue(proposal.can_approve, (proposal.issues, [(r.status, r.reason) for r in proposal.rows]))
        result = changes.approve(proposal, self.inputs)
        self.assertEqual(result.status, 'approved', result)
        return result

    def test_single_half_delete_preserves_pm_and_audits_exact_source(self):
        ids = self.add()
        before = self.rows()
        proposal = self.command('Delete Khan at CGH on 01/06/2027 morning.')
        self.assertEqual(self.rows(), before)
        self.assertEqual(len(proposal.rows), 1)
        self.assertEqual(proposal.rows[0].assignment.session, 'AM')
        table = changes.preview_table(proposal)[0]
        self.assertIn('January 06, 2027 | AM', table['Before'])
        self.assertEqual(table['After'], 'Deleted')
        self.assertEqual(self.approve(proposal).results[0].status, 'deleted')
        self.assertEqual([(r['id'], r['half_day']) for r in self.rows()], [(ids[1], 'PM')])
        audit = self.rows('approved_actions')[0]
        self.assertEqual(audit['action'], 'DELETE')
        self.assertEqual(json.loads(audit['before_json']), [before[0]])
        self.assertEqual(json.loads(audit['after_json']), [])
        self.assertEqual(changes.approve(proposal, self.inputs).status, 'already_applied')
        self.assertEqual(len(self.rows('approved_actions')), 1)

    def test_bulk_delete_omission_matches_only_existing_filtered_records(self):
        self.add()
        self.add(day='2027-01-07', session='PM')
        self.add(provider=2)
        self.add(day='2027-01-08', location=2)
        proposal = self.command('Delete Khan at CGH from 2027-01-06 to 2027-01-08.')
        self.assertEqual(len(proposal.rows), 2)
        self.assertEqual([r.assignment.session for r in proposal.rows], [FULL_DAY, 'PM'])
        self.approve(proposal)
        self.assertEqual(len(self.rows()), 4)
        self.assertEqual({(r['provider_id'], r['location_id']) for r in self.rows()}, {(2, 1), (1, 2)})

    def test_no_matches_or_no_selection_cannot_approve(self):
        for proposal in (self.command('Delete Khan CGH 2027-01-06'), self.preview([], action='DELETE'),
                         self.command('Move Khan from CGH to RVC on 2027-01-06 morning')):
            self.assertFalse(proposal.can_approve)
            self.assertIn('No matching', proposal.issues[0])
            self.assertEqual(changes.approve(proposal, self.inputs).status, 'rejected')
        self.assertEqual(self.rows(), [])

    def test_move_does_not_accept_only_the_existing_portion_of_a_multi_date_request(self):
        self.add(session='AM')
        proposal = self.command('Move Khan from CGH to RVC on 2027-01-06 morning and 2027-01-07 afternoon')
        self.assertFalse(proposal.can_approve)
        self.assertEqual(proposal.rows, ())
        self.assertIn('Select bulk', proposal.issues[0])
        self.assertEqual(len(self.rows()), 1)

    def test_structured_filters_and_multiple_half_selection(self):
        self.add()
        self.add(provider=2, day='2027-01-07')
        matches = actions.find_assignments('2027-01-06', '2027-01-07', session='AM')
        self.assertEqual(len(matches), 2)
        self.assertTrue(all(a['half_day'] == 'AM' for a in matches))
        self.approve(self.preview([i for a in matches for i in a['entry_ids']], action='DELETE'))
        self.assertEqual([r['half_day'] for r in self.rows()], ['PM', 'PM'])

    def test_modify_each_field_preserves_unspecified_fields(self):
        for key, value in [('provider_id', 2), ('location_id', 2), ('entry_date', '2027-01-07'), ('session', 'PM')]:
            with self.subTest(key=key):
                with db.get_conn() as conn:
                    conn.execute('DELETE FROM schedule_entries')
                proposal = self.preview(self.add(session='AM'), {key: value})
                table = changes.preview_table(proposal)[0]
                self.assertIn('Dr. Sarah Khan', table['Before'])
                self.assertNotEqual(table['Before'], table['After'])
                self.approve(proposal)
                expected = dict(provider_id=1, location_id=1, entry_date='2027-01-06', half_day='AM')
                expected['half_day' if key == 'session' else key] = value
                self.assertEqual({k: self.rows()[0][k] for k in expected}, expected)

    def test_move_half_preserves_other_half_and_omitted_session_keeps_source(self):
        ids = self.add()
        self.approve(self.command('Move Khan from CGH to Riverside Clinic on 01/06/2027 morning.'))
        self.assertEqual([(r['location_id'], r['half_day']) for r in self.rows()], [(1, 'PM'), (2, 'AM')])
        self.assertEqual(self.rows()[0]['id'], ids[1])
        self.add(day='2027-01-07')
        proposal = self.command('Move Khan from CGH to RVC on January 7, 2027')
        self.assertEqual(proposal.rows[0].assignment.session, FULL_DAY)
        self.approve(proposal)
        self.assertEqual({r['location_id'] for r in self.rows() if r['entry_date'] == '2027-01-07'}, {2})

    def test_structured_partial_modify_does_not_default_to_full_day(self):
        ids = self.add()
        self.approve(self.preview(ids[:1], {'location_id': 2, 'session': None}))
        self.assertEqual({(r['location_id'], r['half_day']) for r in self.rows()}, {(1, 'PM'), (2, 'AM')})

    def test_bulk_modification_and_newly_added_unselected_half_is_preserved(self):
        a = self.add(session='AM')
        b = self.add(provider=2, session='AM')
        proposal = self.preview(a + b, {'entry_date': date(2027, 1, 8)})
        self.add(session='PM')
        result = self.approve(proposal)
        self.assertEqual([r.status for r in result.results], ['modified', 'modified'])
        self.assertEqual({(r['provider_id'], r['entry_date'], r['half_day']) for r in self.rows()},
                         {(1, '2027-01-08', 'AM'), (2, '2027-01-08', 'AM'), (1, '2027-01-06', 'PM')})

    def test_source_metadata_change_requires_review_and_lower_limit_blocks_approval(self):
        a = self.add()
        b = self.add(day='2027-01-07')
        proposal = self.preview(a + b, action='DELETE')
        with patch.dict('os.environ', {'SCHEDULER_MAX_ASSIGNMENTS': '1'}):
            self.assertEqual(changes.approve(proposal, self.inputs).status, 'rejected')
        with db.get_conn() as conn:
            conn.execute("UPDATE providers SET full_name='Renamed Khan' WHERE id=1")
        self.assertEqual(changes.approve(proposal, self.inputs).status, 'rejected')
        self.assertEqual(len(self.rows()), 4)

    def test_invalid_destinations_and_noop_block_approval_and_remain_renderable(self):
        ids = self.add()
        for replacement in ({'location_id': 3}, {'entry_date': '2027-02-30'}, {'session': 'night'},
                            {'provider_id': 999}, {}, {'location_id': 1}):
            with self.subTest(replacement=replacement):
                proposal = self.preview(ids, replacement)
                self.assertFalse(proposal.can_approve)
                changes.preview_table(proposal)
                self.assertEqual(changes.approve(proposal, self.inputs).status, 'rejected')
        self.assertEqual(len(self.rows()), 2)

    def test_unselected_half_and_unrelated_booking_conflict(self):
        ids = self.add()
        self.assertEqual(self.preview(ids[:1], {'session': 'PM'}).rows[0].status, 'conflict')
        self.add(day='2027-01-07', session='AM')
        proposal = self.preview(ids, {'entry_date': '2027-01-07'})
        self.assertFalse(proposal.can_approve)
        self.assertEqual(changes.approve(proposal, self.inputs).status, 'rejected')
        self.assertEqual(len(self.rows()), 3)

    def test_within_batch_conflict(self):
        a = self.add(session='AM')
        b = self.add(day='2027-01-07', session='AM')
        proposal = self.preview(a + b, {'entry_date': '2027-01-08'})
        self.assertEqual([r.status for r in proposal.rows], ['valid', 'conflict'])
        self.assertEqual(changes.approve(proposal, self.inputs).status, 'rejected')
        self.assertEqual(len(self.rows()), 2)

    def test_final_state_allows_swapping_selected_sources(self):
        a = self.add(session='AM')
        b = self.add(day='2027-01-07', session='AM')
        first = self.preview(a, {'entry_date': '2027-01-07'}).rows[0].assignment
        second = self.preview(b, {'entry_date': '2027-01-06'}).rows[0].assignment
        self.approve(changes.preview_assignments([first, second], 'Modify assignments', self.inputs))
        self.assertEqual({r['entry_date'] for r in self.rows()}, {'2027-01-06', '2027-01-07'})
        self.assertEqual(len(self.rows('approved_actions')), 2)

    def test_edited_or_deleted_source_rejects_whole_batch(self):
        for action in ('DELETE', 'MODIFY'):
            with self.subTest(action=action):
                with db.get_conn() as conn:
                    conn.execute('DELETE FROM schedule_entries')
                a, b = self.add(session='AM'), self.add(day='2027-01-07', session='AM')
                proposal = self.preview(a + b, {'location_id': 2} if action == 'MODIFY' else {}, action)
                with db.get_conn() as conn:
                    conn.execute("UPDATE schedule_entries SET source='external' WHERE id=?", (b[0],))
                self.assertEqual(changes.approve(proposal, self.inputs).status, 'rejected')
                with db.get_conn() as conn:
                    conn.execute('DELETE FROM schedule_entries WHERE id=?', (b[0],))
                self.assertEqual(changes.approve(proposal, self.inputs).status, 'rejected')
                self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.rows('approved_batches'), [])

    def test_new_destination_conflict_and_mapping_change_revalidate(self):
        ids = self.add(session='AM')
        proposal = self.preview(ids, {'entry_date': '2027-01-07', 'location_id': 2})
        self.add(location=2, day='2027-01-07', session='AM')
        self.assertEqual(changes.approve(proposal, self.inputs).status, 'rejected')
        with db.get_conn() as conn:
            conn.execute("DELETE FROM schedule_entries WHERE entry_date='2027-01-07'")
            conn.execute('DELETE FROM provider_location_map WHERE provider_id=1 AND location_id=2')
        self.assertEqual(changes.approve(proposal, self.inputs).status, 'rejected')
        self.assertEqual(self.rows()[0]['id'], ids[0])

    def test_destination_audit_and_receipt_failure_roll_back_sources(self):
        ids = self.add()
        before = self.rows()
        for table in ('schedule_entries', 'approved_actions', 'approved_batches'):
            with self.subTest(table=table):
                proposal = self.preview(ids, {'location_id': 2})
                with db.get_conn() as conn:
                    conn.execute(f"CREATE TRIGGER stop_write BEFORE INSERT ON {table} BEGIN SELECT RAISE(ABORT,'fail'); END")
                self.assertEqual(changes.approve(proposal, self.inputs).status, 'error')
                self.assertEqual(self.rows(), before)
                self.assertEqual(self.rows('approved_batches'), [])
                self.assertEqual(self.rows('approved_actions'), [])
                with db.get_conn() as conn:
                    conn.execute('DROP TRIGGER stop_write')

    def test_delete_rollback_modify_audit_and_repeat_protection(self):
        ids = self.add()
        with db.get_conn() as conn:
            conn.execute("CREATE TRIGGER no_delete BEFORE DELETE ON schedule_entries WHEN OLD.half_day='PM' BEGIN SELECT RAISE(ABORT,'fail'); END")
        self.assertEqual(changes.approve(self.preview(ids, action='DELETE'), self.inputs).status, 'error')
        self.assertEqual(len(self.rows()), 2)
        with db.get_conn() as conn:
            conn.execute('DROP TRIGGER no_delete')
        proposal, old = self.preview(ids, {'location_id': 2}), self.rows()
        self.approve(proposal)
        audit = self.rows('approved_actions')[0]
        self.assertEqual(json.loads(audit['before_json']), old)
        self.assertEqual(json.loads(audit['after_json']), self.rows())
        self.assertEqual(audit['action'], 'MODIFY')
        self.assertEqual(changes.approve(proposal, self.inputs).status, 'already_applied')
        self.assertEqual(len(self.rows('approved_actions')), 1)

    def test_changed_inputs_batch_limit_and_duplicate_source_references(self):
        a, b = self.add(), self.add(day='2027-01-07')
        proposal = self.preview(a, action='DELETE')
        self.assertEqual(changes.approve(proposal, {'source': 'changed'}).status, 'rejected')
        with patch.dict('os.environ', {'SCHEDULER_MAX_ASSIGNMENTS': '1'}):
            self.assertFalse(self.preview(a + b, action='DELETE').can_approve)
            with self.assertRaises(ValueError):
                actions.find_assignments('2027-01-06', '2027-01-07')
            self.assertFalse(self.command('Delete Khan CGH 2027-01-06 and 2027-01-07').can_approve)
        row = proposal.rows[0].assignment
        self.assertFalse(changes.preview_assignments([row, row], 'Delete assignments', self.inputs).can_approve)
        self.assertEqual(len(self.rows()), 4)

    def test_practice_scope_on_source_destination_calendar_and_copy(self):
        with db.get_conn() as conn:
            conn.execute("INSERT INTO practices VALUES (2,'Other')")
            conn.execute("INSERT INTO providers VALUES (9,2,'Dr. Other','OT')")
            conn.execute("INSERT INTO locations VALUES (9,2,'Other Hospital','OTH')")
            conn.execute('INSERT INTO provider_location_map VALUES (9,9)')
        foreign = self.add(9, 9, session='AM')
        self.assertEqual(actions.find_assignments('2027-01-06', '2027-01-06'), [])
        self.assertEqual(db.get_month_entries(2027, 1), [])
        self.assertFalse(self.preview(foreign, action='DELETE').can_approve)
        self.assertFalse(changes.preview_copy('entry', foreign[0], ['2027-01-07'], self.inputs).can_approve)
        local = self.add(session='AM')
        self.assertFalse(self.preview(local, {'provider_id': 9, 'location_id': 9}).can_approve)
        with self.assertRaises(ValueError):
            actions.find_assignments('2027-01-06', '2027-01-06', provider_id=9)

    def test_delete_still_allowed_after_source_mapping_removed(self):
        self.add(session='AM')
        with db.get_conn() as conn:
            conn.execute('DELETE FROM provider_location_map WHERE provider_id=1 AND location_id=1')
        self.approve(self.command('Delete Khan CGH 2027-01-06'))
        self.assertEqual(self.rows(), [])

    def test_unsupported_ambiguous_invalid_commands_never_fall_through_to_add(self):
        self.add()
        self.add(day='2027-01-07')
        before = self.rows()
        commands = ['Modify Khan CGH 2027-01-06', 'Remove Khan CGH 2027-01-06', 'Delete Add Khan CGH 2027-01-06',
                    'Move Khan CGH 2027-01-06', 'Delete Khan CGH tomorrow',
                    'Delete Khan CGH 13/06/2027', 'Delete Khan CGH 02/29/2027',
                    'Delete Khan CGH 2027-01-07 to 2027-01-06',
                    'Delete Khan and Unknown CGH 2027-01-06',
                    'Delete Khan CGH 2027-01-06 except holidays',
                    'Move Khan from CGH to RVC from 2027-01-06 to 2027-01-07',
                    'Move Khan from CGH to RVC on 2027-01-06 morning or afternoon']
        for command in commands:
            with self.subTest(command=command):
                proposal = self.command(command)
                self.assertFalse(proposal.can_approve, command)
                self.assertEqual(proposal.rows, ())
                self.assertEqual(changes.approve(proposal, self.inputs).status, 'rejected')
                self.assertEqual(self.rows(), before)

    def test_mixed_date_delete_keeps_session_associations_and_written_preview(self):
        self.add()
        self.add(day='2027-01-07')
        proposal = self.command('Delete Khan CGH 01/07/2027 afternoon and 2027-01-06 morning')
        self.assertEqual([(r['Date'], r['Session']) for r in changes.preview_table(proposal)],
                         [('January 06, 2027', 'AM'), ('January 07, 2027', 'PM')])
        self.approve(proposal)
        self.assertEqual({(r['entry_date'], r['half_day']) for r in self.rows()},
                         {('2027-01-06', 'PM'), ('2027-01-07', 'AM')})

    def test_add_records_action_audit_too(self):
        self.approve(self.command('Khan CGH 01/06/2027'))
        audit = self.rows('approved_actions')[0]
        self.assertEqual(audit['action'], 'ADD')
        self.assertEqual(json.loads(audit['before_json']), [])
        self.assertEqual(json.loads(audit['after_json']), self.rows())

    def test_additive_migration_preserves_legacy_rows_receipts_and_is_idempotent(self):
        self.add()
        with db.get_conn() as conn:
            conn.execute("INSERT INTO approved_batches(batch_id,payload_hash) VALUES ('old','hash')")
            conn.execute('DROP TABLE approved_actions')
        before, receipts = self.rows(), self.rows('approved_batches')
        db.init_db()
        db.init_db()
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.rows('approved_batches'), receipts)
        self.assertEqual(self.rows('approved_actions'), [])


if __name__ == '__main__':
    unittest.main()
