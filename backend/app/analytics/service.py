import uuid
from collections.abc import Collection
from typing import Any

from sqlalchemy import any_, distinct, func, select
from sqlalchemy.orm import Session, aliased

from app.datasets.query import AGE_GROUPS, Filters, age_group, child_conditions, submission_conditions
from app.models import ORG_TYPES, Child, HealthWorker, Organization, Submission

DIMENSIONS: dict[str, Any] = {
    "final_status": Child.final_status,
    "muac_status": Child.muac_status,
    "wfh_status": Child.wfh_status,
    "sex": Child.sex,
    "age_group": age_group,
    "caste": Child.caste,
    "disability": Child.disability,
    "measured_before": Child.measured_before,
    "previous_status": Child.previous_status,
    "oedema": Child.oedema,
}
# 'normal' is the form's own code for a healthy result; anything else was marked by the form.
needs_attention = Child.final_status.is_not(None) & (Child.final_status != "normal")


def _children(db: Session, f: Filters, scope: Collection[uuid.UUID], *columns: Any) -> Any:
    return (
        select(*columns)
        .select_from(Child)
        .join(Submission, Submission.id == Child.submission_id)
        .where(*submission_conditions(db, f, scope), *child_conditions(f))
    )


def level_below(db: Session, f: Filters, scope: Collection[uuid.UUID]) -> str:
    """The organisation level to break down by: one step below what is being looked at."""
    ids = [f.organization_id] if f.organization_id else list(scope)
    types = db.scalars(select(Organization.organization_type).where(Organization.id.in_(ids))).all()
    top = min((ORG_TYPES.index(t) for t in types), default=0)
    if not f.organization_id and len(types) > 1:
        return ORG_TYPES[max(top, 1)]  # several assignments: compare them side by side
    return ORG_TYPES[min(top + 1, len(ORG_TYPES) - 1)]


def by_geography(db: Session, f: Filters, scope: Collection[uuid.UUID], level: str) -> list[dict]:
    # Aggregate per stored organisation first, then roll up the few resulting rows.
    leaf = _children(
        db,
        f,
        scope,
        Child.organization_id.label("organization_id"),
        func.count().label("children"),
        func.count().filter(needs_attention).label("attention"),
    )
    leaf_rows = leaf.group_by(Child.organization_id).subquery()
    own, ancestor = aliased(Organization), aliased(Organization)
    query = (
        select(ancestor.id, ancestor.name, func.sum(leaf_rows.c.children), func.sum(leaf_rows.c.attention))
        .select_from(leaf_rows)
        .join(own, own.id == leaf_rows.c.organization_id)
        .outerjoin(ancestor, (ancestor.id == any_(own.path)) & (ancestor.organization_type == level))
        .group_by(ancestor.id, ancestor.name)
        .order_by(func.sum(leaf_rows.c.children).desc(), ancestor.name)
    )
    return [
        {"id": i, "name": name or f"No {level} registered", "children": int(n), "attention": int(a)}
        for i, name, n, a in db.execute(query)
    ]


def distributions(db: Session, f: Filters, scope: Collection[uuid.UUID]) -> dict[str, list[dict]]:
    """All categorical breakdowns in one table scan."""
    inner = _children(db, f, scope, *[e.label(k) for k, e in DIMENSIONS.items()]).subquery()
    columns = [inner.c[k] for k in DIMENSIONS]
    query = select(func.grouping(*columns), *columns, func.count()).group_by(func.grouping_sets(*columns))
    result: dict[str, list[dict]] = {k: [] for k in DIMENSIONS}
    keys = list(DIMENSIONS)
    full = (1 << len(keys)) - 1
    for mask, *values, count in db.execute(query):
        # grouping() has a 0 bit for the one column this row is grouped by.
        position = len(keys) - (full ^ mask).bit_length()
        result[keys[position]].append({"value": values[position], "count": count})
    for rows in result.values():
        rows.sort(key=lambda r: (-r["count"], r["value"] or ""))
    order = {name: n for n, name in enumerate(AGE_GROUPS)}  # ages read naturally from young to old
    result["age_group"].sort(key=lambda r: order.get(r["value"], len(order)))
    return result


def dashboard(db: Session, f: Filters, scope: Collection[uuid.UUID]) -> dict:
    totals: Any = db.execute(
        _children(
            db,
            f,
            scope,
            func.count(),
            func.count(distinct(Child.submission_id)),
            func.count().filter(needs_attention),
            func.count().filter(Child.measured_before == "yes"),
            func.count().filter(Child.quality_flags != []),
        )
    ).one()
    submissions = select(func.count(), func.min(Submission.program_date), func.max(Submission.program_date)).where(
        *submission_conditions(db, f, scope)
    )
    count, first, last = db.execute(submissions).one()
    if child_conditions(f):
        count = totals[1]  # only visits with a matching child
    month = func.to_char(Submission.program_date, "YYYY-MM").label("month")
    trend: Any = _children(db, f, scope, month, func.count(), func.count().filter(needs_attention)).where(
        Submission.program_date.is_not(None)
    )
    flag = func.unnest(Child.quality_flags).label("flag")
    flags = _children(db, f, scope, flag).subquery()
    workers = (
        select(HealthWorker.hw_post, func.count())
        .join(Submission, Submission.id == HealthWorker.submission_id)
        .where(*submission_conditions(db, f, scope))
        .group_by(HealthWorker.hw_post)
        .order_by(func.count().desc())
    )
    level = level_below(db, f, scope)
    return {
        "totals": {
            "submissions": count,
            "children": totals[0],
            "needs_attention": totals[2],
            "measured_before": totals[3],
            "quality_flagged": totals[4],
        },
        "period": {"first": first, "last": last},
        "geography": {"level": level, "rows": by_geography(db, f, scope, level)},
        "trend": [
            {"month": m, "children": n, "attention": a} for m, n, a in db.execute(trend.group_by(month).order_by(month))
        ],
        "distributions": distributions(db, f, scope),
        "quality_flags": [
            {"value": v, "count": n}
            for v, n in db.execute(
                select(flags.c.flag, func.count()).group_by(flags.c.flag).order_by(func.count().desc())
            )
        ],
        "health_worker_posts": [{"value": v, "count": n} for v, n in db.execute(workers)],
    }


def crosstab(db: Session, f: Filters, scope: Collection[uuid.UUID], row: str, column: str) -> list[dict]:
    inner = _children(
        db, f, scope, DIMENSIONS[row].label("row_value"), DIMENSIONS[column].label("column_value")
    ).subquery()
    query = select(inner.c.row_value, inner.c.column_value, func.count()).group_by(
        inner.c.row_value, inner.c.column_value
    )
    return [{"row": r, "column": c, "count": n} for r, c, n in db.execute(query)]
