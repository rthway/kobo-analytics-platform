# Import strategy

Export from KoboToolbox as **XLS, "XML values and headers", all versions**. Do not edit or re-save the file.

## Steps

1. **Upload.** Extension, signature, size, unpacked size and macros are checked. The same file cannot be processed twice at once.
2. **Field matching.** Only column names and types are read. Each platform field gets a suggested column; the uploader checks, corrects and confirms them. No records are read before this.
3. **Preview** (background). Counts, unknown areas and issues, using the confirmed matches. Nothing is written to the data tables, and the matches can still be changed.
4. **Confirmation** by the person who uploaded it, choosing how to treat existing records.
5. **Import** (background) in one transaction: everything is saved, or nothing. Records are classified again, because data may have changed since the preview.

## Field matching

- A suggestion comes from the last finished import, then the same name (with or without a Kobo group prefix), then a similar name such as `gender` for `sex`. Anything not matched by its own name is marked "Please check".
- Province, district, palika, child number and Kobo's identifiers are required. A column can fill only one field.
- `_id`, `_uuid`, `meta/rootUuid` and `_submission_time` are always matched automatically, because duplicate detection depends on them.
- Unmatched columns are not lost: every original cell is kept in `raw`.
- The confirmed matches are stored with the import and in the audit log.
- **Correcting a match later:** import a *newer* export with the right match. Records whose matches changed count as changed, so they are updated and the old version is kept. Re-importing the same file reports a conflict instead, because it is not newer.

## Updating only some columns

In the matching step, "Only the columns I choose" limits what may change in **stored** records. New submissions are still added in full, unless "do not add new records" is chosen at confirmation.

- The choice is stored in `field_mapping` as `update` per sheet. It is never remembered for the next file.
- Values are compared column by column, so other differences are ignored and the preview counts only real changes.
- Empty or unreadable cells keep the stored value. A value can therefore not be cleared this way; use a full update.
- Children are found by `child_sn` and are not added or removed. A child that is not stored is reported.
- Province, district, palika and ward can only be updated together. Identifiers and `child_sn` cannot be updated.
- Health workers have no identifier, so they are not updated.
- The file must still be newer, the area rules still apply, and the earlier version is kept in the history.
- For a stored record, required cells that are not being updated may be empty.
- A later full import is always compared again, so it can still bring in the other columns.

## Template

**Download template** on the import page gives an empty workbook with instructions and the codes of the importer's areas. It is for data that is not in KoboToolbox, and for corrections.

- Rows are linked by typed numbers: `_index` in `submission`, `_parent_index` in the other sheets.
- Each downloaded copy has its own identifier in the first row of `Instructions`. An empty `_uuid` is derived from it and `_index`, so uploading the same copy again **updates** its rows, and another copy adds new ones.
- An empty `_submission_time` takes the program date.
- "Newer" uses the time the file was last saved.
- To correct a stored record, paste its Submission UUID from Data Explorer into `_uuid`.

## What happens to each submission

| Situation | Result |
|---|---|
| Not stored yet | Inserted |
| Stored, same content | Skipped |
| Stored, different content, this export is **newer** | Updated in "update" mode, after saving the old version; otherwise skipped |
| Stored, different content, this export is **not newer** | Conflict: the stored record is kept and the row reported |
| Repeated in the file | First kept, the rest reported |
| Missing identifier, time or area; repeated `child_sn` | Rejected with a reason |
| Area not registered | Rejected, unless "create these areas" is chosen |
| Area outside the importer's scope | Rejected |

**"Newer"** uses the creation time Kobo writes inside the workbook, because the export has no modification date. Renaming the file is harmless; re-saving it in Excel is not recommended.

## Limits

- Submissions deleted in Kobo are not deleted here.
- Files are limited to 50 MB (`MAX_UPLOAD_MB`). 10,000 submissions with 50,000 children took about a minute on a laptop.
- The uploaded file is deleted after the import. Its name, checksum and every original cell remain in the database.
