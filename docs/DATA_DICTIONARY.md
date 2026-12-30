# Data dictionary

Generated from the import mapping in `backend/app/imports/parser.py`, which is the authority.

*Personal* columns are shown as `***` to users without the `data.view_pii` permission. An unreadable *required* value rejects the submission; an unreadable optional value is stored empty with a warning. Every original cell is kept in the `raw` column.

## Sheet `submission` → table `submissions`

| Kobo column | Database column | Type | Required | Personal |
|---|---|---|---|---|
| `start` | `started_at` | date-time (Nepal) |  |  |
| `end` | `ended_at` | date-time (Nepal) |  |  |
| `consent` | `consent` | choice code |  |  |
| `program_date` | `program_date` | date |  |  |
| `province` | `province_code` | choice code | yes |  |
| `district` | `district_code` | choice code | yes |  |
| `palika` | `palika_code` | choice code | yes |  |
| `ward` | `ward_no` | whole number |  |  |
| `place` | `place` | text |  | yes |
| `_gps_latitude` | `gps_latitude` | decimal |  | yes |
| `_gps_longitude` | `gps_longitude` | decimal |  | yes |
| `_gps_altitude` | `gps_altitude` | decimal |  | yes |
| `_gps_precision` | `gps_precision` | decimal |  |  |
| `_id` | `kobo_id` | whole number |  |  |
| `_uuid` | `kobo_uuid` | UUID | yes |  |
| `meta/rootUuid` | `root_uuid` | UUID |  |  |
| `_submission_time` | `submission_time` | date-time (UTC) | yes |  |
| `_validation_status` | `validation_status` | choice code |  |  |
| `_status` | `kobo_status` | choice code |  |  |
| `_submitted_by` | `submitted_by` | text |  | yes |
| `__version__` | `form_version` | choice code |  |  |

## Sheet `child` → table `children`

| Kobo column | Database column | Type | Required | Personal |
|---|---|---|---|---|
| `child_sn` | `child_sn` | choice code | yes |  |
| `child_name` | `child_name` | text |  | yes |
| `caste` | `caste` | choice code |  |  |
| `disability` | `disability` | choice code |  |  |
| `sex` | `sex` | choice code |  |  |
| `dob` | `dob` | date |  | yes |
| `age_months` | `age_months` | whole number |  |  |
| `measured_before` | `measured_before` | choice code |  |  |
| `previous_status` | `previous_status` | choice code |  |  |
| `muac` | `muac_mm` | decimal |  |  |
| `muac_status` | `muac_status` | choice code |  |  |
| `method` | `method` | choice code |  |  |
| `height` | `height_cm` | decimal |  |  |
| `height_corrected` | `height_corrected_cm` | decimal |  |  |
| `weight` | `weight_kg` | decimal |  |  |
| `zscore` | `zscore` | decimal |  |  |
| `wfh_status` | `wfh_status` | choice code |  |  |
| `oedema` | `oedema` | choice code |  |  |
| `final_status` | `final_status` | choice code |  |  |
| `guardian_mobile` | `guardian_mobile` | text |  | yes |

## Sheet `health_worker` → table `health_workers`

| Kobo column | Database column | Type | Required | Personal |
|---|---|---|---|---|
| `hw_name` | `hw_name` | text |  | yes |
| `hw_post` | `hw_post` | choice code |  |  |
| `hw_mobile` | `hw_mobile` | text |  | yes |

## Derived columns

| Column | Meaning |
|---|---|
| `organization_id` | Lowest registered area matching province/district/palika/ward |
| `content_hash` | Fingerprint used to detect changed submissions |
| `quality_flags` | Automatic warnings, below |

| Flag | Condition |
|---|---|
| `zscore_implausible` | z-score beyond ±5 (WHO) |
| `status_contradicts_zscore` | z-score below -2 but status `normal` |
| `age_over_59_months` | Outside the under-five group |
| `age_contradicts_dob` | Age differs from date of birth by more than a month |
| `muac_implausible` | MUAC outside 60-250 mm (chosen for this project to catch unit errors; not a WHO limit) |
| `no_measurement` | Neither MUAC nor z-score |

## Kept as original only

`training_note`, `gps`, `muac_text`, `muac_note`, `method_label`, `height_adj`, `who_*`, `sd*`, `median_1`, `z_lms`, `wfh_text`, `final_text` and all `*_note` columns are display texts or intermediate calculations. New columns are also kept in `raw` and listed in `dataset_fields`, marked sensitive until reviewed.
