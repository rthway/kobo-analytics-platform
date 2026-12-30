"""Builds synthetic Kobo exports with the same sheets and headers as the real form."""

import copy
import uuid
from datetime import datetime, timedelta

from openpyxl import Workbook

MAIN = [
    "start", "end", "training_note", "consent", "program_date", "province", "district", "palika", "ward", "place",
    "gps", "_gps_latitude", "_gps_longitude", "_gps_altitude", "_gps_precision", "_id", "_uuid", "_submission_time",
    "_validation_status", "_status", "_submitted_by", "__version__", "meta/rootUuid", "_index",
]  # fmt: skip
CHILD = [
    "child_sn", "child_name", "caste", "disability", "sex", "dob", "age_months", "measured_before", "previous_status",
    "muac", "muac_status", "method", "height", "height_corrected", "weight", "zscore", "wfh_status", "oedema",
    "final_status", "guardian_mobile", "_index", "_parent_table_name", "_parent_index", "_submission__uuid",
]  # fmt: skip
WORKER = ["hw_name", "hw_post", "hw_mobile", "_index", "_parent_index", "_submission__uuid"]
EXPORTED = datetime(2026, 1, 10, 12)
BHIMESHWOR = ("bagmati", "dolakha", "dolakha_bhimeshwor_m")
KALINCHOWK = ("bagmati", "dolakha", "dolakha_kalinchowk_m")


def child(sn="1", **values):
    base = {
        "child_sn": sn, "child_name": f"Synthetic Child {sn}", "caste": "janajati", "disability": "no", "sex": "female",
        "dob": datetime(2025, 1, 1), "age_months": 12, "measured_before": "no", "muac": 140, "muac_status": "normal",
        "method": "height", "height": 75, "height_corrected": "75.7", "weight": 9, "zscore": "-0.4",
        "wfh_status": "normal", "oedema": "none", "final_status": "normal", "guardian_mobile": "9800000000",
    }  # fmt: skip
    return base | values


def submission(place=BHIMESHWOR, ward=1, children=None, workers=None, **values):
    uid = str(uuid.uuid4())
    base = {
        "start": datetime(2026, 1, 5, 10), "end": datetime(2026, 1, 5, 10, 10), "consent": "yes",
        "program_date": datetime(2026, 1, 5), "province": place[0], "district": place[1], "palika": place[2],
        "ward": ward, "place": "Synthetic Place", "_gps_latitude": 27.7, "_gps_longitude": 86.1, "_id": uuid.uuid4().int % 10**9,
        "_uuid": uid, "_submission_time": datetime(2026, 1, 5, 4, 25), "_status": "submitted_via_web",
        "meta/rootUuid": f"uuid:{uid}",
    }  # fmt: skip
    return {
        "main": base | values,
        "children": children if children is not None else [child()],
        "workers": workers if workers is not None else [{"hw_name": "Synthetic Worker", "hw_post": "fchv", "hw_mobile": "9811111111"}],
    }  # fmt: skip


def edited(original, **child_changes):
    """The same submission after an edit in Kobo: new _uuid, same rootUuid."""
    result = copy.deepcopy(original)
    result["main"]["_uuid"] = str(uuid.uuid4())
    result["children"][0].update(child_changes)
    return result


def write(path, submissions, exported=EXPORTED, days_later=0, drop=(), rename=None):
    """rename: {column: new header}, as when a question is renamed in the form."""
    rename = rename or {}
    book = Workbook()
    main = book.active
    main.title = "National Nutrition Screening..."
    children, workers = book.create_sheet("child"), book.create_sheet("health_worker")
    headers = [h for h in MAIN if h not in drop]
    for sheet, names in ((main, headers), (children, CHILD), (workers, WORKER)):
        sheet.append([rename.get(h, h) for h in names])
    child_index = worker_index = 0
    for index, s in enumerate(submissions, start=1):
        main.append([(s["main"] | {"_index": index}).get(h) for h in headers])
        link = {"_parent_index": index, "_submission__uuid": s["main"]["_uuid"]}
        for c in s["children"]:
            child_index += 1
            children.append([(c | link | {"_index": child_index}).get(h) for h in CHILD])
        for w in s["workers"]:
            worker_index += 1
            workers.append([(w | link | {"_index": worker_index}).get(h) for h in WORKER])
    book.properties.created = exported + timedelta(days=days_later)
    book.save(path)
    return path


if __name__ == "__main__":  # python -m tests.workbook out.xlsx: a small synthetic export for end-to-end tests
    import sys

    rows = [submission(children=[child("1"), child("2", zscore="10.1")]), submission(KALINCHOWK)]
    write(sys.argv[1], rows, exported=datetime.now())
