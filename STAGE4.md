# Stage 4: DELETE and MODIFY with approval

The transcript editor supports ADD, DELETE and a narrow MOVE grammar. The new
**Delete or modify existing assignments** section supports selecting multiple
existing logical assignments and changing provider, location, date or session.
All paths reuse the immutable preview, Edit/Cancel, input invalidation, atomic
approval and durable submission receipts. Interpretation and selection do not
write schedules. No bulk action is executed from an unreviewed command.

## Commands and date rules

| Command | Preview behavior |
|---|---|
| `Delete Khan at CGH on 2027-01-06 morning.` | Delete only the existing AM row; any PM row remains |
| `Delete Khan at CGH from 2027-01-06 to 2027-01-08.` | All existing sessions for Khan at CGH in the inclusive range |
| `Delete Khan and Rao CGH 01/06/2027` | All existing matching sessions for both providers on January 6 |
| `Delete Khan CGH 01/07/2027 afternoon and 2027-01-06 morning` | January 7 PM and January 6 AM; no global AM/PM combination |
| `Move Khan from CGH to Riverside Clinic on 2027-01-06 morning.` | Change only that existing AM assignment's location; preserve PM |
| `Move Khan from CGH to RVC on January 6, 2027` | Preserve the source's actual sessions: an AM source stays AM; a matching full day stays Full day |

- Master-data names, unique surnames and location acronyms resolve using the
  existing exact alias rules. Ambiguous names, unknown names and uncertain
  fuzzy matches block the whole request.
- `MM/DD/YYYY` always means month/day/year. `01/06/2027` means **January 06,
  2027**; `13/06/2027` never falls back to June 13. ISO and written-month formats
  remain supported. Invalid dates, months, leap days and reversed ranges fail.
  Preview dates use written months/four-digit years; stored dates remain ISO.
- DELETE omission means **all existing matching sessions**, not a new Full day
  assignment. A matching AM+PM pair at the same provider/location/date previews
  as one Full day assignment; an unmatched half previews as AM or PM.
- Explicit date/session clauses retain their associations. `morning and
  afternoon` attached to one date selects both sessions. Alternatives such as
  `morning or afternoon`, unsupported portions and unclear associations block
  the complete command.
- DELETE/MOVE require explicit calendar dates or inclusive ranges. Relative or
  recurring destructive commands (`tomorrow`, `next month`, `every Monday`)
  are deliberately unsupported. Use explicit years in written dates; yearless
  written dates retain the established reference-year policy.
- MOVE commands change location only, must name one provider and one explicit
  date/session pattern, and resolve to **one logical source assignment**.
  Multi-date/range requests and more than one match require explicit
  selection in the structured controls; nothing is partially moved. An empty
  match produces a clear message and no approval option.
- Free-form `Modify`, `Change`, `Remove`, combined action clauses and unsupported
  MOVE wording are rejected. Use the structured controls for other modifications.
  Supported actions are explicitly dispatched; unsupported commands cannot become ADD.

## Selecting and modifying existing assignments

1. Filter by provider/location (or all within the active practice), inclusive
   start/end dates and all sessions/AM/PM. Source date inputs use MM/DD/YYYY.
2. Explicitly select one or more matching assignments. Nothing is preselected.
   To change one half of a full day, filter **AM** or **PM** before selecting it.
3. Choose DELETE or MODIFY. For MODIFY, each destination defaults to **Keep
   unchanged**. Check **Change date** to set an exact replacement date; all other
   source dates remain unchanged. No omitted modification becomes Full day.
4. Preview selected changes. Review action, official provider/location, written
   date, session, logical count, validation reasons and **Before / After** values.
   Edit or change any source/destination input to discard the old preview.
   Cancel discards it without writing. Approve is enabled only if every row is valid.

A new date applies to every selected assignment; it is not a date shift. If
that produces overlapping destinations, the whole batch is blocked. Changing a
selected Full day explicitly to AM replaces that entire selected Full day with
AM; filter AM first if the existing PM must remain. Unchanged/no-op selections
are rejected with guidance to choose a change or deselect the unchanged source.

The POC's active practice is 1, matching its master-data lists. Source selection,
calendar loading, copy selection and destination validation are scoped to that
practice. Cross-practice source/destination IDs cannot be approved. DELETE can
remove an existing assignment whose allowed mapping was subsequently removed;
MODIFY destinations always require a current allowed mapping.

`SCHEDULER_MAX_ASSIGNMENTS` retains default **500 logical assignments**. It
applies to complete selections, command expansion, previews and approval.
Oversized requests are rejected, never truncated. A full-day pair counts once;
an explicitly selected half counts once. Feedback reports deleted/modified
counts and persists across reruns; calendar labels refresh after approval.

## Atomic saves and audit migration

Each proposed DELETE/MODIFY freezes the IDs and complete values of its exact
source rows. Approval takes `BEGIN IMMEDIATE`, checks its durable batch receipt,
checks every source still exists with identical values, rechecks master details,
and validates destinations against the **proposed final schedule**. Only records
being replaced are excluded from booking checks; destination collisions inside
the proposed batch still block approval. Valid swaps of selected records work.
All source deletes happen before destination inserts within that transaction.

An edited/deleted source, mapping change, new conflict or database failure saves
nothing from the whole batch and requires new review. Unselected records are
not overwritten. Replaying an approved batch returns already-applied without
executing its actions again, even though its old source IDs no longer exist.

`db.init_db()` adds `approved_actions` using `CREATE TABLE IF NOT EXISTS`, without
rewriting schedules or existing `approved_batches`. Each new approved action
records its action, ordered position, `before_json` and `after_json`, linked to
its batch receipt. JSON contains exact physical record IDs, provider/location
IDs, ISO dates, AM/PM and source values. DELETE has an empty after set; ADD has
an empty before set. Historical receipts are preserved without fabricated audit
records. Schedule changes, receipt and all audit records commit or roll back
together. There is no undo UI in this stage.

## Automated verification

```powershell
& '.\.venv ProviderScheduler\Scripts\python.exe' -m unittest discover -s tests -q
```

Tests use temporary databases only. Coverage includes single/bulk deletion,
partial full days, all four modification fields, multi-selection, mappings,
unrelated/within-batch conflicts, valid swaps, stale/deleted sources, metadata
changes, rollback on write/receipt/audit failure, no interpretation/Edit/Cancel
writes, input invalidation, repeated approval, limits, practice isolation,
additive migration and every Stage 1/2/3 regression. Streamlit AppTest stubs
calendar/microphone widgets; subsequent user-performed browser/microphone
results are recorded in the completed verification section below.

Implementation verification on November 13, 2026: **139 tests passed**, including
all existing regressions. Original database SHA-256 remained
`D8C8383D235F4EA3B70A38060E60D7F6B5312C9E1DF545E69572A0C511B93E96`.
No original-database migration was run during implementation or testing.

## Disposable launch

Do not run migration/manual tests against the original database. Use a new
source-only directory; previous disposable instances can remain untouched.
Use an unused port (8505 here) and a normal terminal for speech network access.

```powershell
Set-Location 'C:\Users\bjaya\Desktop\Tiatech\Scheduler\Code'
$stage4Python = Join-Path (Get-Location).Path '.venv ProviderScheduler\Scripts\python.exe'
$stage4Scratch = Join-Path ([System.IO.Path]::GetTempPath()) ('scheduler-stage4-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $stage4Scratch | Out-Null
Copy-Item -LiteralPath app.py,db.py,nlu_parser.py,command_parser.py,assignment_actions.py,changes.py,scheduling.py,voice.py -Destination $stage4Scratch
Write-Output "Disposable directory: $stage4Scratch"
Push-Location -LiteralPath $stage4Scratch
try {
    & $stage4Python -m streamlit run app.py --server.address=127.0.0.1 --server.port=8505 --server.headless=true --browser.gatherUsageStats=false
} finally { Pop-Location }
```

Open **http://127.0.0.1:8505**. Close/restart the server after source updates;
refresh alone may leave imported modules cached. Never copy the original DB.

## Manual browser checklist (completed; results below)

Use independent dates below and verify each preview before approval. On a fresh
disposable DB, first approve `Khan and Rao CGH 2027-01-06 to 2027-01-08`:
six Full day assignments, twelve physical rows, one receipt, six audit actions.

1. **No writes / partial delete:** Interpret `Delete Khan at CGH on 01/06/2027
   morning.` Expect one AM deletion with Before/After. Edit, regenerate and
   Cancel: twelve rows remain. Regenerate/approve: one deleted, eleven rows;
   Khan's Jan 6 PM remains with its original ID. Calendar shows the PM suffix.
2. **Partial move:** Interpret `Move Khan from CGH to Riverside Clinic on
   2027-01-07 morning.` Check Before CGH / After Riverside Clinic, same date/AM.
   Approve: one modified; Jan 7 PM remains at CGH. Eleven total physical rows.
3. **All destination fields:** In the structured section filter Khan/CGH,
   Jan 8 only, AM; select that half. MODIFY to Rao / LKH / Jan 10 / PM.
   Check all Before/After fields. Change a destination input: old approval
   disappears. Restore, regenerate, approve: one modified; Khan Jan 8 PM
   remains, Rao Jan 10 PM appears, eleven total rows.
4. **Bulk deletion / omissions:** `Delete Rao at CGH from 2027-01-06 to
   2027-01-08` previews three Full day deletions. Cancel then regenerate/approve:
   three logical deletions/six rows removed; five physical rows remain. The
   unrelated Rao/LKH Jan 10 PM record survives. Reinterpret: no matches, no approval.
5. **Bulk controls / conflicts:** Add `Ortiz CGH 2027-01-20 and 2027-01-21
   mornings`. Filter/select both. MODIFY to the same new date, Jan 22, retaining
   AM: within-batch conflict blocks the whole selection. Cancel. Modify both
   to RVC with **Change date unchecked**: two valid rows, dates unchanged,
   no writes until approval.
6. **Stale source:** Leave that two-row RVC modification preview open in tab A.
   In tab B approve `Move Ortiz from CGH to LKH on 2027-01-21 morning`.
   Tab A approval must reject all changes and require review. Jan 20 stays CGH;
   Jan 21 remains LKH; no RVC assignment or receipt from the rejected batch.
7. **New destination conflict:** Add Khan/CGH Jan 24 AM. In tab A select it and
   preview MODIFY to RVC Jan 25 AM. In tab B approve Khan/CGH Jan 25 AM.
   Tab A approval must reject without deleting/moving its Jan 24 source.
8. **Validation / dates / ambiguity:** Try Khan -> LKH (invalid mapping),
   `Delete Khan CGH 13/06/2027`, `Delete Khan CGH 02/29/2027`, unknown names,
   `Delete Khan CGH tomorrow`, and `Modify Khan CGH 2027-01-06`. Each must block
   approval without falling through to ADD. A MOVE range with several actual
   matches, e.g. `Move Khan from CGH to RVC from 2027-01-06 to 2027-01-08`,
   must ask for explicit structured selection. Verify DELETE mixed
   ISO/slash clauses and written-month previews; same-date combined sessions
   still select both halves.
9. **Duplicates / limits / reruns:** Refresh after approval: no new
   receipt/audit or duplicate action. Same-token replay is automated coverage;
   the normal UI removes its approval controls after saving.
   Reinterpreting commands uses current sources (no-match or conflict as
   appropriate). Test an oversized complete selection with a lower limit only
   in a restarted disposable process; reject rather than truncate. Restore
   the default afterward. Recheck calendar month/year navigation, persistent
   feedback, microphone capture and transcript clearing after command approval.
10. **Audit:** Read the disposable DB with SQLite URI `mode=ro` and
    `PRAGMA query_only=ON`. Check `approved_batches` joined to `approved_actions`:
    successful logical action counts, exact before/after row sets, empty DELETE
    after sets, and no receipts/audits for cancelled, invalid or stale batches.

Live checks are not marked passed by automated results. Month duplication,
saved recurring rules, multi-select calendar date picker, undo UI and LLM
integration remain deferred.

## Manual verification run (completed, November 13–December 3, 2026)

- Branch `feature/scheduling-enhancements`; implementation commit `874c16a`.
- Disposable source-only instance: http://127.0.0.1:8505, directory
  `C:\Users\bjaya\AppData\Local\Temp\scheduler-stage4-eafe1fd5-ba4b-4c3c-af75-7075da74e8d6`.
  Source hashes match the clean implementation checkout. Batch limit 500 is
  process-local. Previous disposable instances/databases were left untouched.
- Health 200; read-only baseline: **0 schedule rows, 0 receipts, 0 audit actions**.
  Original database hash unchanged; Microsoft/ untouched.
- Browser checks were user-performed and marked passed only after confirmation.
  Automated results are separate from browser verification. No Stage 5 work or
  push. The table below is the final status; chronological notes retain earlier
  pending observations and their subsequent resolutions.

| Verification | Status | Evidence |
|---|---|---|
| Branch, commit, disposable setup and original preservation | Pass (shell/read-only) | Correct branch/commit, health 200, empty disposable database, original hash unchanged |
| Fixture setup | Pass (user browser + read-only) | Six valid Full day assignments approved; exact 12 rows, one receipt and six ADD audit actions verified |
| Before/after preview accuracy | Pass (user browser + read-only) | Exact DELETE sources and four-field MODIFY before/after values confirmed |
| Single and bulk DELETE via controls/commands | Pass (user browser + read-only) | Single/bulk structured DELETE, typed and corrected spoken DELETE; AM removal preserved original PM IDs; no-match blocked approval |
| Provider/location/date/session MODIFY and unchanged fields | Pass (user browser + read-only) | All four fields changed as previewed; location-only MOVE preserved provider/date/session and unselected PM |
| Invalid mappings and destination/batch conflicts | Pass (user browser + read-only) | One invalid/conflicted row blocked the whole batch; a new conflict after preview saved neither modification |
| Stale/deleted sources and atomic approval | Pass (user browser + read-only) | Stale structured preview discarded; command DELETE with removed source reached transaction validation and saved neither deletion |
| Edit/Cancel and changed-input invalidation | Pass (user browser + read-only) | Previews discarded without schedules/receipts/audits; destination-input change invalidated approval |
| Repeat submissions, calendar labels and logical counts | Pass (browser refresh + automated replay) | Refresh created no duplicates; same-token replay tested automatically; calendar year transition and AM/PM/full-day labels confirmed |
| Month-first dates and command microphone capture | Pass (user browser) | January/February slash dates, invalid month/leap day, reversed mixed clauses; mic captured command, provider mishearing corrected before interpretation |
| Batch limit | Pass (user browser + read-only) | Temporary limit-1 instance rejected the whole two-date DELETE without truncation; main limit stayed 500 |
| Audit before/after exactness | Pass (read-only) | All 30 audit actions replayed across 16 receipts to exactly reconstruct 14 saved physical rows |
| Stage 1/2/3/4 automated regressions | Pass (automated only) | 139 tests, temporary databases; test-only calendar setup fix 4212ff3 |

Verification test-only fix: `4212ff3`; implementation: `874c16a`. The separate
documentation commit records this completed run. No application-code fix was
needed and no original database migration was run.

- November 15: user confirmed fixture preview and approval feedback (6 added,
  0 skipped, 0 failed), plus January 6/7/8 full-day calendar labels for Khan
  and Rao at CGH. Read-only query confirms exactly twelve expected AM/PM rows,
  one receipt and six ADD audit actions. Every ADD before set is empty and the
  combined after sets exactly match the saved rows. Khan Jan 6 AM/PM IDs are
  captured in the disposable database for the upcoming partial-deletion check.
- User confirmed the partial DELETE preview (Khan/CGH Jan 6 AM only), then
  reported approving instead of performing the requested Edit check. Edit
  remains pending, not passed. Read-only verification confirms 11 schedule
  rows, two receipts and seven audit actions. Only source ID 1 (AM) was deleted;
  PM remains with original ID 2. The DELETE before set exactly matches the
  original AM row and its after set is empty. Browser feedback/calendar results
  for this approval still require confirmation.
- User subsequently confirmed partial-delete feedback (1 deleted, 0 skipped,
  0 failed), Khan Jan 6 PM calendar label and unchanged Rao full-day label.
  Confirmed MOVE preview for Khan Jan 7 AM, CGH -> Riverside Clinic with all
  other fields unchanged. User performed Edit (preview discarded, draft
  editable), regenerated the same preview, then Cancel (preview discarded,
  calendar unchanged). Read-only counts remain 11 rows, two receipts and seven
  audits; Jan 7 remains CGH AM/PM with original IDs 3/4. Edit/Cancel write
  nothing. Destination-input invalidation remains pending.
- November 17: user confirmed regenerated MOVE preview and approval feedback
  (1 modified, 0 skipped, 0 failed), plus Jan 7 Riverside AM / CGH PM calendar
  labels. Read-only counts: 11 rows, three receipts, eight audit actions. The
  MODIFY audit before set exactly matches original AM ID 3 at CGH and its
  after set matches the new Riverside AM row. PM remains at CGH with ID 4.
  Provider, date and session were preserved by the location-only MOVE.
- User confirmed structured selection of Khan/CGH Jan 8 AM, then valid
  before/after preview changing all four fields to Rao/LKH Jan 10 PM.
  Changing destination session to AM without Edit discarded approval; restoring
  PM and regenerating restored the correct preview. User approved and confirmed
  1 modified / 0 skipped / 0 failed, Khan Jan 8 PM preserved and Rao Jan 10 PM
  displayed. Read-only counts: 11 rows, four receipts, nine audits. Original PM
  ID 6 remains; original AM ID 5 was replaced. Exact before/after audit matches
  all four approved field changes. No extra approval from the discarded preview.
- User confirmed the bulk DELETE preview for Rao/CGH Jan 6–8 (three Full day
  assignments, excluding Rao/LKH Jan 10 PM), Cancel without calendar changes,
  regenerated preview, and approval feedback 3 deleted / 0 skipped / 0 failed.
  User confirmed all three CGH labels disappeared while LKH Jan 10 PM remained.
  Read-only counts: five schedule rows, five receipts, twelve audit actions.
  Three DELETE audits contain exactly the six original selected AM/PM rows
  and empty after sets. Unrelated Rao/LKH record ID 14 remains unchanged.
- November 17 restart: user reported the application stopped. Restarted the
  same disposable source/database at port 8505, health 200; source hashes still
  match implementation `874c16a`. Read-only baseline remains five schedule rows,
  five receipts and twelve audits, with no Ortiz Jan 14–16 rows. Original
  database hash unchanged; Microsoft/ untouched. No-match command check was
  user-confirmed before interruption. Resume with the unapproved Ortiz fixture
  preview; it must be regenerated because restart clears pending session state.
- November 18: user confirmed the isolated Ortiz fixture preview and approval
  feedback (3 added, 0 skipped, 0 failed) with Jan 14 AM, Jan 15 AM and Jan 16
  PM calendar labels at CGH. Read-only verification confirms exactly those
  three rows and matching ADD audit after sets with empty before sets. Totals:
  eight schedule rows, six receipts and fifteen audit actions. No reset or
  unrelated fixture changes were needed.
- User confirmed structured bulk DELETE selection and preview for Ortiz/CGH
  Jan 14 AM and Jan 15 AM only, with accurate Before / Deleted values and Jan
  16 PM excluded. Approved with 2 deleted / 0 skipped / 0 failed and correct
  calendar removal/preservation. Read-only totals: six schedule rows, seven
  receipts, seventeen audit actions. DELETE before sets exactly match original
  IDs 15/16; after sets are empty. Unselected Jan 16 PM remains with ID 17.
- Microphone captured a spoken DELETE command but misheard Ortiz as "Dr
  artist". User corrected the editable transcript to Ortiz, confirmed one
  valid Jan 16 PM DELETE with accurate Before/After, then approved. User
  confirmed 1 deleted / 0 skipped / 0 failed, calendar label removal, transcript
  clearing and microphone/calendar visible without refresh. Read-only totals:
  five schedule rows, eight receipts, eighteen audits. The last DELETE audit
  exactly matches source ID 17 and has an empty after set; all isolated Ortiz
  Jan 14–16 rows are now gone. Raw misheard text was not interpreted or approved.
- User selected Khan/CGH Jan 6 PM and Rao/LKH Jan 10 PM in structured controls,
  previewed MODIFY location only to RVC with other fields unchanged, and
  confirmed valid Khan / invalid Rao mapping statuses with approval disabled
  for the whole batch. Cancelled, then approved the independent Ortiz/CGH
  Jan 20/21 AM fixture (2 added, 0 skipped, 0 failed; correct calendar labels).
  Read-only counts: seven rows, nine receipts, twenty audits. Both mapping-test
  source records (IDs 2 and 14) remain unchanged; only the two fixture ADD rows
  and their exact audits were added. No receipt/audit from the blocked batch.
- User confirmed a structured two-source MODIFY to Jan 22 AM produces an
  overlapping destination conflict and blocks the entire batch. Cancelled and
  regenerated a valid two-row location-only change to RVC (Change date unchecked;
  provider/dates/AM unchanged), left open in Tab A. On November 23, user confirmed
  Tab B preview and approval of Ortiz/CGH -> LKH Jan 21 AM, with 1 modified /
  0 skipped / 0 failed and correct calendar labels. Read-only baseline before
  Tab A approval: seven rows, ten receipts, twenty-one audits. Jan 20 remains
  original CGH ID 18; Jan 21 is LKH with a new ID. The MOVE audit exactly records
  original source ID 19 and the new LKH row. No RVC or Jan 22 writes occurred.
- Tab A approval attempt reported "Inputs changed. The previous preview was
  discarded; generate a new preview." This passes stale-preview prevention
  through input invalidation, not transactional source revalidation. Read-only
  counts remain seven rows, ten receipts and twenty-one audits; Jan 20 remains
  CGH ID 18 and Jan 21 LKH ID 20. No part of Tab A's batch saved. A separate
  command-preview/deleted-source case remains pending to exercise transaction
  revalidation without the structured selector changing under the preview.
- November 24: user confirmed preview and approval of independent Ortiz/CGH
  Jan 26/27 AM fixture, feedback 2 added / 0 skipped / 0 failed and calendar
  labels. Read-only verification confirms those exact rows and matching ADD
  audit sets. Totals: nine schedule rows, eleven receipts, twenty-three audits.
  Deleted-source transaction check is next; no pending preview should be carried
  over from the prior calendar day.
- User confirmed Tab A's command DELETE preview for Jan 26/27 AM, then Tab B's
  structured single-source Jan 27 AM DELETE preview and approval (1 deleted /
  0 skipped / 0 failed; Jan 27 removed, Jan 26 preserved). Read-only baseline
  before Tab A approval: eight rows, twelve receipts, twenty-four audits.
  Source ID 22 is deleted with an exact DELETE before set and empty after set;
  Jan 26 AM remains at CGH with original ID 21. Transactional rejection in
  Tab A is still pending.
- November 25: user confirmed the expected blocked Tab A result. Read-only
  counts remain eight schedule rows, twelve receipts and twenty-four audits;
  Jan 26 AM remains at CGH with ID 21, and Jan 27 remains deleted. No partial
  deletion, receipt or audit from Tab A. The exact browser message has not yet
  been supplied; transaction-level source validation is not marked passed
  until distinguished from automatic input/day-change invalidation.
- Reran the deleted-source case in one sitting with independent Ortiz/CGH
  Jan 28/29 AM dates (both unused before the case). Tab A approved their ADD
  fixture then previewed two command DELETEs; Tab B used structured single
  DELETE for Jan 29 AM. User reported the exact Tab A result: "Validation
  changed. Nothing saved; generate and review a new preview." and "Delete
  assignments: 0 deleted, 0 skipped, 2 failed (assignments)." This passes
  transaction-level source revalidation. Read-only totals: nine schedule rows,
  fourteen receipts and twenty-seven audits, exactly the prior baseline plus
  two fixture ADDs and one Tab B DELETE. Jan 28 AM remains at CGH; Jan 29 is
  deleted. No partial deletion, receipt or audit from rejected Tab A batch.
- Existing destination conflict passed (user browser): selected Khan/CGH Jan 6
  PM and Rao/LKH Jan 10 PM, proposed both at CGH Jan 7 PM with provider/session
  unchanged. Khan conflicted with unrelated Jan 7 PM ID 4; Rao was valid, but
  approval was disabled for the entire batch. Read-only totals remain nine
  rows, fourteen receipts, twenty-seven audits. Source IDs 2/14 and unrelated
  booking ID 4 remain unchanged. Feb 1 is unused for the next independent test.
- December 3: user completed the independent new-destination-conflict case.
  Tab A previewed both selected sources (Khan/CGH Jan 6 PM, Rao/LKH Jan 10 PM)
  as valid replacements at CGH Feb 1 PM, providers/sessions unchanged. Tab B
  approved Khan/RVC Feb 1 PM. User reported exact Tab A result: "Validation
  changed. Nothing saved; generate and review a new preview." and "Modify
  assignments: 0 modified, 1 skipped, 1 failed (assignments)." Transaction-level
  revalidation passed for the entire batch. Read-only counts: ten rows, fifteen
  receipts, twenty-eight audits. Only Tab B's new ID 25 exists on Feb 1; original
  IDs 2/14 remain unchanged, and no Rao Feb 1 row or Tab A receipt/audit exists.
- User refreshed Tab B after approval and confirmed one Khan/RVC/PM label on
  Feb 1 with no duplicate and no approval preview reappearing. Read-only counts
  remain ten rows, fifteen receipts and twenty-eight audits, with only ID 25
  on Feb 1. Browser rerun/refresh duplicate protection passed; same-token replay
  remains explicitly automated-only coverage (the UI removes the approval).
- User supplied exact rejection messages for DELETE invalid month 13/06/2027
  (no DD/MM fallback), invalid leap day 02/29/2027, unsupported free-form MODIFY,
  relative-date DELETE tomorrow, unknown provider list (no Khan-only subset),
  and multi-date MOVE requiring structured selection. Each blocked approval
  without falling through to ADD or applying a recognized subset. Read-only
  totals remain ten rows, fifteen receipts, twenty-eight audits. Ortiz Feb 5/6
  is unused for an independent full-day/mixed-clause preview fixture.
- User approved the isolated Ortiz/CGH Feb 5/6 Full day fixture (2 added /
  0 skipped / 0 failed and correct full-day calendar labels). Confirmed reverse
  mixed-format DELETE clauses preview exactly Feb 5 AM / Feb 6 PM, cancelled,
  then confirmed same-date "morning and afternoon" previews one Full day DELETE
  for Feb 5 only. Last preview remains unapproved. Read-only totals: fourteen
  schedule rows, sixteen receipts, thirty audits. All four fixture AM/PM rows
  and exact ADD audit after sets remain; no DELETE from these previews saved.
- Lower-limit browser check passed: a temporary process at port 8506 used
  limit 1 against the disposable DB, while main port 8505 retained limit 500.
  User reported "Request exceeds the configured limit of 1 logical assignments.
  Narrow the dates or providers." for the two-date DELETE; no truncated preview
  or approval was offered. Temporary limit-1 process was then stopped, main app
  remains running. Counts stayed fourteen rows, sixteen receipts, thirty audits.
- Read-only audit replay passed for every approved batch in receipt order:
  each before set exactly matched the then-existing rows, sources were removed
  before destinations, no resulting provider/date/session duplicates existed,
  and the replayed final state exactly matched all fourteen saved rows. Sixteen
  receipts contain thirty actions: 18 ADD, 9 DELETE, 3 MODIFY. Original database
  SHA-256 remains unchanged. Final browser month/year navigation is pending.
- Final navigation passed (user browser): empty December 2026 grid, January
  assignments restored after Next month, then February showing Khan/RVC Feb 1
  PM and Ortiz/CGH Feb 5/6 Full day labels. Read-only logical counts confirm
  nine January labels and three February labels. Final physical totals stayed
  **14 rows, 16 receipts, 30 audits**; no navigation writes.
- December 3 regression rerun initially exposed two tests depending on the live
  displayed month. In December, adding their December conflict also changed
  the unrelated copy selector and discarded approval before the transaction
  those tests intended to exercise. Test-only fix `4212ff3` pins their displayed
  calendar to November 2026, outside the conflict month. All **139 tests passed**
  afterward, including the affected approval/microphone tests and all prior
  regressions, using temporary databases. No runtime code changed, so no browser
  behavior was altered or required a new application deployment.
- Original database SHA-256 remains
  `D8C8383D235F4EA3B70A38060E60D7F6B5312C9E1DF545E69572A0C511B93E96`.
  Microsoft/ and prior disposable databases remain untouched. Main app remains
  at port 8505 with limit 500; temporary limit-1 port 8506 has been stopped.
- **No outstanding failures or pending requested browser checks.** Same-token
  replay, synthetic practice isolation and forced database/audit rollback are
  automated coverage, not claimed as live browser actions. No Stage 5 or push.
