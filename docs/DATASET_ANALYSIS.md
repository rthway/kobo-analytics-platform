# Dataset analysis

Source: one KoboToolbox export, "National Nutrition Screening Program - राष्ट्रिय पोषण लेखाजोखा (Demo)", all versions, exported 2026-12-29 07:24:55. The file was only read, never changed.

**It holds one demo submission.** The structure below is certain. Value ranges, the full list of choice codes and typical error rates cannot be known until real data is imported.

## Sheets

| Sheet | Rows | Columns | Meaning |
|---|---|---|---|
| `National Nutrition Screening...` | 1 | 24 | One field submission (visit) |
| `child` | 1 | 61 | Repeat group: children measured in the visit |
| `health_worker` | 1 | 15 | Repeat group: staff present |

`child` and `health_worker` link to the submission with `_submission__uuid` = `_uuid` (many to one).

## Identifiers

| Field | Finding | Use |
|---|---|---|
| `meta/rootUuid` | Stays the same when a submission is edited in Kobo | **Primary key for duplicates** |
| `_uuid` | Replaced on every edit | Links sheets; fallback key; also unique |
| `_id` | Numeric Kobo id | Stored for reference |
| `_index`, `_parent_index` | Row numbers within one export | Never used as identifiers |
| `child_sn` | Serial number within a submission | Child key together with the submission |

There is no identifier for a child across visits. Matching by name would be unreliable, so children are **not** tracked over time.

## Sample record (personal values removed)

| Submission | | Child | |
|---|---|---|---|
| program_date | 2026-12-29 | sex / age_months | male / 8 |
| province / district | madhesh / parsa | caste / disability | madhesi / no |
| palika / ward | parsa_bahudarmai_m / 1 | muac / muac_status | 145 / normal |
| consent | yes | height / height_corrected | 80 / 80.7 |
| _status | submitted_via_web | weight / zscore | 22 / 10.1 |
| health worker post | fchv | wfh_status / final_status | normal / normal |

## Data quality findings

1. **An implausible measurement is classified as normal.** 22 kg at 80 cm gives a weight-for-height z-score of +10.1 (recomputed from the LMS values in the file with the WHO rule for scores beyond 3 SD). WHO treats values beyond ±5 as implausible. The form neither warns nor marks high values. *Recommendation: add a constraint to the form.*
2. **Location mismatch.** The record says Parsa, but its GPS point is in the Kathmandu area at 1,260 m. Expected for a demo; worth checking in real data. The platform has no boundary data, so it does not check this.
3. **Two time conventions.** `start`/`end` are Nepal time; `_submission_time` is UTC (they agree to the second once 5:45 is added).
4. **Numbers stored as text**: `zscore`, `height_corrected`, `child_sn`, `who_*`, `sd*`.
5. **Note columns** (`*_note`) are always empty; they are on-screen messages.
6. `measured_before` is `no`, so `previous_status` is empty and its codes are unknown.
7. With one record there are no duplicates or spelling variants to observe. The importer handles both.

## Differences from the project brief

- **No follow-up data exists.** Completed and pending follow-ups cannot be calculated and are not shown. `measured_before` and `previous_status` are the nearest fields.
- The record is from Madhesh, not Bagmati/Dolakha. The Kobo codes for Bhimeshwor and Kalinchowk are therefore **unknown**; those in `backend/app/seed.json` follow the one observed pattern and must be checked against real data (Organizations → Edit).
