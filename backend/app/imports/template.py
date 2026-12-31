"""The Excel template: the form's own sheets and columns, empty, with instructions and area codes."""

import io
import uuid
from collections.abc import Collection

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.spreadsheet import safe_cell
from app.imports.parser import LINK, SHEETS, TEMPLATE_SHEET, TEMPLATE_TITLE
from app.models import Organization
from app.organizations.scope import in_scope

# Filled in by Kobo or a phone, so there is nothing to type.
LEFT_OUT = {
    "start", "end", "_gps_altitude", "_gps_precision", "_id", "meta/rootUuid", "_validation_status", "_status",
    "_submitted_by", "__version__",
}  # fmt: skip
FORMATS = {"date": "yyyy-mm-dd", "code": "@", "text": "@", "uuid": "@"}
TYPES = {
    "date": "Date (AD), such as 2026-01-05", "code": "Choice code, as in the Kobo form", "text": "Text",
    "int": "Whole number", "number": "Number", "uuid": "Identifier", "utc_datetime": "Date and time (UTC)",
}  # fmt: skip
NOTES = {
    "_index": "Your own number for the submission: 1, 2, 3 …",
    "_parent_index": "The _index of the submission this row belongs to",
    "_uuid": "Leave empty for a new submission. To correct a stored one, paste its Submission UUID from Data Explorer",
    LINK: "Leave empty. Only used in files from KoboToolbox",
    "_submission_time": "Leave empty. The program date is used",
    "program_date": "Date (AD), such as 2026-01-05",
    "province": "Code from the 'Area codes' sheet",
    "district": "Code from the 'Area codes' sheet",
    "palika": "Code from the 'Area codes' sheet",
    "child_sn": "1, 2, 3 … within one submission",
    "muac": "Number, in millimetres",
    "height": "Number, in centimetres",
    "height_corrected": "Number, in centimetres",
    "weight": "Number, in kilograms",
}
REQUIRED = {"_index", "_parent_index", "program_date", "province", "district", "palika", "child_sn"}
STEPS = (
    "Fill in one row per submission in 'submission', then one row per child in 'child' and per worker in"
    " 'health_worker'. Do not rename the columns.",
    "Give every submission a number in _index, and repeat it in _parent_index for its children and health workers.",
    "Save as .xlsx and upload it under Data Import. A preview is shown before anything is saved.",
    "Uploading this same file again corrects the submissions it added. Download a new template for new submissions;"
    " reusing an old one would overwrite its earlier submissions.",
    "To correct one column of stored records, fill in _index, _uuid, child_sn and that column, then choose"
    " 'Only the columns I choose' when matching fields. Empty cells keep the stored value.",
)
HEAD = Font(bold=True)
MUST = PatternFill("solid", fgColor="FDE68A")


def _columns(kind: str) -> list[tuple[str, str]]:
    fields = [(n, type_) for n, (_, type_, *_) in SHEETS[kind].items() if n not in LEFT_OUT]
    if kind == "submission":
        return [("_index", "int"), *fields]
    return [("_parent_index", "int"), *fields, (LINK, "uuid")]


def build(db: Session, scope: Collection[uuid.UUID]) -> bytes:
    book = Workbook()
    guide = book.active
    assert guide is not None
    guide.title = TEMPLATE_SHEET
    # The identifier makes the row numbers of this copy unique; see parser._complete.
    guide.append([TEMPLATE_TITLE, str(uuid.uuid4()), "Keep this first row: it identifies the file"])
    guide.append([])
    for number, step in enumerate(STEPS, start=1):
        guide.append([f"{number}. {step}"])
        guide.merge_cells(start_row=guide.max_row, end_row=guide.max_row, start_column=1, end_column=4)
        guide.cell(guide.max_row, 1).alignment = Alignment(wrap_text=True, vertical="top")
        guide.row_dimensions[guide.max_row].height = 32
    guide.append([])
    guide.append(["Sheet", "Column", "What to enter", "Required"])
    for cell in (guide["A1"], *guide[guide.max_row]):
        cell.font = HEAD
    for kind in SHEETS:
        sheet = book.create_sheet(kind)
        for position, (name, type_) in enumerate(_columns(kind), start=1):
            cell = sheet.cell(1, position, name)
            cell.font = HEAD
            if name in REQUIRED:
                cell.fill = MUST
            column = sheet.column_dimensions[get_column_letter(position)]
            column.width = max(14, len(name) + 3)
            column.number_format = FORMATS.get(type_, "General")
            guide.append([kind, name, NOTES.get(name, TYPES[type_]), "Yes" if name in REQUIRED else ""])
        sheet.freeze_panes = "B2"
    for letter, width in zip("ABCD", (38, 40, 90, 10), strict=True):
        guide.column_dimensions[letter].width = width

    areas = book.create_sheet("Area codes")
    areas.append(["province", "district", "palika", "Province", "District", "Municipality"])
    for cell in areas[1]:
        cell.font = HEAD
    known = {o.id: o for o in db.scalars(select(Organization))}
    rows = []
    for palika in db.scalars(
        select(Organization).where(Organization.organization_type == "municipality", in_scope(scope))
    ):
        above = {known[i].organization_type: known[i] for i in palika.path if i in known}
        if "province" in above and "district" in above:
            trail = (above["province"], above["district"], palika)
            rows.append([safe_cell(v) for v in (*(o.code for o in trail), *(o.name for o in trail))])
    for row in sorted(rows):
        areas.append(row)
    for letter in "ABCDEF":
        areas.column_dimensions[letter].width = 28
    areas.freeze_panes = "A2"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
