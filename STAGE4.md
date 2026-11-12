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
calendar/microphone widgets; live browser/microphone results remain **pending**.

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

## Manual browser checklist (pending)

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
