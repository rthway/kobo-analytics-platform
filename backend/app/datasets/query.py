"""Columns, filters and scope for record queries.

The explorer, exports and analytics all build their SQL here, so one set of authorisation and
masking rules applies to every way of reading records.
"""

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ColumnElement, Select, String, any_, case, exists, literal, or_, select
from sqlalchemy.orm import Session, aliased

from app.models import Child, HealthWorker, Organization, Submission
from app.organizations.scope import get_org, scoped_org_ids

Province, District, Municipality, Leaf = (aliased(Organization, name=n) for n in ("prov", "dist", "muni", "leaf"))
MASK = "***"

AGE_GROUPS = {"0-5": (0, 5), "6-23": (6, 23), "24-59": (24, 59), "60+": (60, None)}
age_group = case(
    *[
        (Child.age_months >= low if high is None else Child.age_months.between(low, high), literal(name))
        for name, (low, high) in AGE_GROUPS.items()
    ],
)

Code = Field(None, max_length=100)


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date_from: date | None = None
    date_to: date | None = None
    organization_id: uuid.UUID | None = None
    sex: str | None = Code
    age_group: str | None = Field(None, pattern=r"^(0-5|6-23|24-59|60\+)$")
    final_status: str | None = Code
    muac_status: str | None = Code
    wfh_status: str | None = Code
    measured_before: str | None = Code
    caste: str | None = Code
    disability: str | None = Code
    quality_flag: str | None = Code


CODE_FILTERS = ("sex", "final_status", "muac_status", "wfh_status", "measured_before", "caste", "disability")


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    expression: Any
    kind: str = "text"  # text | code | number | date | datetime | list
    pii: bool = False


_GEOGRAPHY = [
    Column("program_date", "Program date", Submission.program_date, "date"),
    Column("province", "Province", Province.name),
    Column("district", "District", District.name),
    Column("municipality", "Municipality", Municipality.name),
    Column("ward_no", "Ward", Submission.ward_no, "number"),
]
_SOURCE = [
    Column("submission_time", "Submitted at", Submission.submission_time, "datetime"),
    Column("kobo_id", "Kobo ID", Submission.kobo_id, "number"),
    Column("root_uuid", "Submission UUID", Submission.root_uuid.cast(String)),
]
ENTITIES: dict[str, tuple[Any, list[Column]]] = {
    "children": (
        Child,
        [
            *_GEOGRAPHY,
            Column("child_sn", "Child no.", Child.child_sn),
            Column("child_name", "Child name", Child.child_name, pii=True),
            Column("sex", "Sex", Child.sex, "code"),
            Column("dob", "Date of birth", Child.dob, "date", pii=True),
            Column("age_months", "Age (months)", Child.age_months, "number"),
            Column("caste", "Caste / ethnicity", Child.caste, "code"),
            Column("disability", "Disability", Child.disability, "code"),
            Column("measured_before", "Measured before", Child.measured_before, "code"),
            Column("previous_status", "Previous status", Child.previous_status, "code"),
            Column("muac_mm", "MUAC (mm)", Child.muac_mm, "number"),
            Column("muac_status", "MUAC status", Child.muac_status, "code"),
            Column("method", "Height method", Child.method, "code"),
            Column("height_cm", "Height (cm)", Child.height_cm, "number"),
            Column("height_corrected_cm", "Corrected height (cm)", Child.height_corrected_cm, "number"),
            Column("weight_kg", "Weight (kg)", Child.weight_kg, "number"),
            Column("zscore", "Weight-for-height z-score", Child.zscore, "number"),
            Column("wfh_status", "Weight-for-height status", Child.wfh_status, "code"),
            Column("oedema", "Oedema", Child.oedema, "code"),
            Column("final_status", "Final status", Child.final_status, "code"),
            Column("quality_flags", "Quality flags", Child.quality_flags, "list"),
            Column("guardian_mobile", "Guardian mobile", Child.guardian_mobile, pii=True),
            *_SOURCE,
        ],
    ),
    "submissions": (
        Submission,
        [
            *_GEOGRAPHY,
            Column("place", "Place", Submission.place, pii=True),
            Column("consent", "Consent", Submission.consent, "code"),
            Column("gps_latitude", "Latitude", Submission.gps_latitude, "number", pii=True),
            Column("gps_longitude", "Longitude", Submission.gps_longitude, "number", pii=True),
            Column("gps_precision", "GPS precision (m)", Submission.gps_precision, "number"),
            Column("started_at", "Started at", Submission.started_at, "datetime"),
            Column("ended_at", "Ended at", Submission.ended_at, "datetime"),
            Column("submitted_by", "Submitted by", Submission.submitted_by, pii=True),
            Column("validation_status", "Validation status", Submission.validation_status, "code"),
            Column("kobo_status", "Kobo status", Submission.kobo_status, "code"),
            Column("form_version", "Form version", Submission.form_version),
            Column("updated_at", "Last changed here", Submission.updated_at, "datetime"),
            *_SOURCE,
        ],
    ),
    "health_workers": (
        HealthWorker,
        [
            *_GEOGRAPHY,
            Column("hw_name", "Name", HealthWorker.hw_name, pii=True),
            Column("hw_post", "Post", HealthWorker.hw_post, "code"),
            Column("hw_mobile", "Mobile", HealthWorker.hw_mobile, pii=True),
            *_SOURCE,
        ],
    ),
}


def child_conditions(f: Filters) -> list[ColumnElement[bool]]:
    result: list[ColumnElement[bool]] = [
        getattr(Child, key) == value for key in CODE_FILTERS if (value := getattr(f, key)) is not None
    ]
    if f.age_group:
        low, high = AGE_GROUPS[f.age_group]
        result.append(Child.age_months >= low)
        if high is not None:
            result.append(Child.age_months <= high)
    if f.quality_flag == "any":
        result.append(Child.quality_flags != [])
    elif f.quality_flag:
        result.append(Child.quality_flags.contains([f.quality_flag]))
    return result


def submission_conditions(db: Session, f: Filters, scope: Collection[uuid.UUID]) -> list[ColumnElement[bool]]:
    """Always contains the scope restriction; the requested organisation can only narrow it."""
    result: list[ColumnElement[bool]] = [Submission.organization_id.in_(scoped_org_ids(scope))]
    if f.organization_id:
        org = get_org(db, f.organization_id, scope)
        result.append(Submission.organization_id.in_(scoped_org_ids([org.id])))
    if f.date_from:
        result.append(Submission.program_date >= f.date_from)
    if f.date_to:
        result.append(Submission.program_date <= f.date_to)
    return result


def _search(entity: str, term: str, can_view_pii: bool) -> ColumnElement[bool]:
    columns = ENTITIES[entity][1]
    # Searching a masked column would reveal it one guess at a time.
    searchable = [c.expression for c in columns if c.kind in ("text", "code") and (can_view_pii or not c.pii)]
    return or_(*[e.icontains(term, autoescape=True) for e in searchable])


def visible_columns(entity: str, keys: list[str] | None = None) -> list[Column]:
    if entity not in ENTITIES:
        raise HTTPException(404, "Unknown record type")
    columns = ENTITIES[entity][1]
    if not keys:
        return columns
    by_key = {c.key: c for c in columns}
    if unknown := [k for k in keys if k not in by_key]:
        raise HTTPException(422, f"Unknown column: {unknown[0][:50]}")
    return [by_key[k] for k in dict.fromkeys(keys)]


def record_query(
    db: Session,
    entity: str,
    f: Filters,
    scope: Collection[uuid.UUID],
    can_view_pii: bool,
    columns: list[Column],
    search: str | None = None,
    sort: str | None = None,
    descending: bool = False,
) -> Select[Any]:
    model = ENTITIES[entity][0]
    # Masked in SQL: hidden values never leave the database.
    selected = [
        literal(MASK).label(c.key) if c.pii and not can_view_pii else c.expression.label(c.key) for c in columns
    ]
    query = select(model.id.label("id"), *selected).select_from(model)
    if model is not Submission:
        query = query.join(Submission, Submission.id == model.submission_id)
    query = query.join(Leaf, Leaf.id == Submission.organization_id)
    for ancestor, type_ in ((Province, "province"), (District, "district"), (Municipality, "municipality")):
        query = query.outerjoin(ancestor, (ancestor.id == any_(Leaf.path)) & (ancestor.organization_type == type_))
    query = query.where(*submission_conditions(db, f, scope))
    conditions = child_conditions(f)
    if conditions and entity == "children":
        query = query.where(*conditions)
    elif conditions:
        query = query.where(exists().where(Child.submission_id == Submission.id, *conditions))
    if search and (term := search.strip()):
        query = query.where(_search(entity, term, can_view_pii))

    order = Submission.program_date
    if sort:
        column = visible_columns(entity, [sort])[0]
        if column.pii and not can_view_pii:
            raise HTTPException(403, "You cannot sort by a hidden column")
        order = column.expression
    else:
        descending = True
    return query.order_by(order.desc().nulls_last() if descending else order.asc().nulls_last(), model.id)
