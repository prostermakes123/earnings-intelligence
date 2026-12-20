"""Personal finance: budgets, income and expenses, recurring items, goals, net worth. Private data."""
from __future__ import annotations

import csv
import hashlib
import io
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..fin_models import BalanceItem, BudgetCategory, CashFlow, FinancialGoal, NetWorthSnapshot, RecurringFlow, utcnow

router = APIRouter(prefix="/api/personal", tags=["personal finance"])
ASSET_CATEGORIES = {"cash", "savings", "investments", "other"}
LIABILITY_CATEGORIES = {"credit_card", "loan", "other"}


def f(x) -> float | None:
    return float(x) if x is not None else None


def _get(session: Session, model, item_id: int):
    row = session.get(model, item_id)
    if row is None:
        raise HTTPException(404, "Not found")
    return row


def _month(value: str) -> str:
    try:
        date.fromisoformat(value + "-01")
    except ValueError:
        raise HTTPException(422, "Month must be YYYY-MM")
    return value


# ------------------------------------------------------------------ categories

class CategoryBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    monthly_limit: Decimal = Field(ge=0)


@router.get("/categories")
def categories(session: Session = Depends(get_db)):
    return {"categories": [{"id": c.id, "name": c.name, "monthly_limit": f(c.monthly_limit)} for c in session.scalars(select(BudgetCategory).order_by(BudgetCategory.name)).all()]}


@router.post("/categories")
def add_category(body: CategoryBody, session: Session = Depends(get_db)):
    if session.scalar(select(BudgetCategory).where(BudgetCategory.name == body.name.strip())):
        raise HTTPException(409, "Category exists")
    c = BudgetCategory(name=body.name.strip(), monthly_limit=body.monthly_limit)
    session.add(c)
    session.commit()
    return {"id": c.id}


@router.put("/categories/{cid}")
def update_category(cid: int, body: CategoryBody, session: Session = Depends(get_db)):
    c = _get(session, BudgetCategory, cid)
    c.name, c.monthly_limit = body.name.strip(), body.monthly_limit
    session.commit()
    return {"id": c.id}


@router.delete("/categories/{cid}")
def delete_category(cid: int, session: Session = Depends(get_db)):
    session.delete(_get(session, BudgetCategory, cid))
    session.commit()
    return {"deleted": cid}


# ------------------------------------------------------------------ income & expenses

class FlowBody(BaseModel):
    kind: str = Field(pattern="^(income|expense)$")
    flow_date: date
    amount: Decimal = Field(gt=0)
    category: str = Field(default="Uncategorized", min_length=1, max_length=80)
    description: str = Field(default="", max_length=300)


@router.get("/flows")
def flows(month: str | None = None, session: Session = Depends(get_db)):
    stmt = select(CashFlow).order_by(CashFlow.flow_date.desc(), CashFlow.id.desc())
    if month:
        start = date.fromisoformat(_month(month) + "-01")
        end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
        stmt = stmt.where(CashFlow.flow_date >= start, CashFlow.flow_date < end)
    return {"flows": [{"id": x.id, "kind": x.kind, "flow_date": x.flow_date.isoformat(), "amount": f(x.amount), "category": x.category,
                       "description": x.description} for x in session.scalars(stmt.limit(2000)).all()]}


@router.post("/flows")
def add_flow(body: FlowBody, session: Session = Depends(get_db)):
    x = CashFlow(**body.model_dump())
    session.add(x)
    session.commit()
    return {"id": x.id}


@router.delete("/flows/{fid}")
def delete_flow(fid: int, session: Session = Depends(get_db)):
    session.delete(_get(session, CashFlow, fid))
    session.commit()
    return {"deleted": fid}


@router.post("/flows/import")
async def import_flows(file: UploadFile = File(...), session: Session = Depends(get_db)):
    """CSV columns: date, description, amount, category, and optionally type (income|expense).
    Without type, negative amounts are expenses. Re-importing the same rows does not duplicate them."""
    raw = await file.read()
    if len(raw) > 5_000_000:
        raise HTTPException(413, "CSV is larger than 5 MB")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    fields = {(x or "").strip().lower() for x in reader.fieldnames or []}
    if not {"date", "amount"} <= fields:
        raise HTTPException(422, "CSV needs at least date and amount columns (plus description, category, type)")
    new, skipped = [], 0
    for n, row in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        try:
            amount = Decimal(row["amount"].replace(",", "").replace("$", ""))
            day = date.fromisoformat(row["date"])
        except (InvalidOperation, ValueError, KeyError):
            raise HTTPException(422, f"Row {n}: needs an ISO date (YYYY-MM-DD) and a numeric amount")
        kind = (row.get("type") or "").lower() or ("expense" if amount < 0 else "income")
        if kind not in ("income", "expense") or amount == 0:
            raise HTTPException(422, f"Row {n}: type must be income or expense and amount non-zero")
        key = hashlib.sha256(f"{day}|{amount}|{row.get('description', '')}|{n}".encode()).hexdigest()[:40]
        if session.scalar(select(CashFlow.id).where(CashFlow.import_key == key)):
            skipped += 1
            continue
        new.append(CashFlow(kind=kind, flow_date=day, amount=abs(amount), category=(row.get("category") or "Uncategorized")[:80],
                            description=row.get("description", "")[:300], import_key=key))
    session.add_all(new)
    session.commit()
    return {"imported": len(new), "skipped_duplicates": skipped}


# ------------------------------------------------------------------ recurring

class RecurringBody(BaseModel):
    kind: str = Field(pattern="^(income|expense)$")
    amount: Decimal = Field(gt=0)
    category: str = Field(default="Uncategorized", min_length=1, max_length=80)
    description: str = Field(default="", max_length=300)
    start_month: str
    end_month: str | None = None


@router.get("/recurring")
def recurring(session: Session = Depends(get_db)):
    return {"recurring": [{"id": r.id, "kind": r.kind, "amount": f(r.amount), "category": r.category, "description": r.description,
                           "start_month": r.start_month, "end_month": r.end_month} for r in session.scalars(select(RecurringFlow)).all()]}


@router.post("/recurring")
def add_recurring(body: RecurringBody, session: Session = Depends(get_db)):
    _month(body.start_month)
    if body.end_month:
        _month(body.end_month)
        if body.end_month < body.start_month:
            raise HTTPException(422, "End month is before start month")
    r = RecurringFlow(**body.model_dump())
    session.add(r)
    session.commit()
    return {"id": r.id}


@router.delete("/recurring/{rid}")
def delete_recurring(rid: int, session: Session = Depends(get_db)):
    session.delete(_get(session, RecurringFlow, rid))
    session.commit()
    return {"deleted": rid}


def month_report(session: Session, month: str) -> dict:
    """Income, spending, savings rate and budget use for one month (recorded flows + active recurring items)."""
    start = date.fromisoformat(month + "-01")
    end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    rows = session.scalars(select(CashFlow).where(CashFlow.flow_date >= start, CashFlow.flow_date < end)).all()
    items = [(r.kind, r.category, r.amount) for r in rows]
    for r in session.scalars(select(RecurringFlow)).all():
        if r.start_month <= month and (r.end_month is None or month <= r.end_month):
            items.append((r.kind, r.category, r.amount))
    income = sum((a for k, _, a in items if k == "income"), Decimal(0))
    spending = sum((a for k, _, a in items if k == "expense"), Decimal(0))
    by_cat: dict[str, Decimal] = {}
    for k, c, a in items:
        if k == "expense":
            by_cat[c] = by_cat.get(c, Decimal(0)) + a
    budgets = {c.name: c.monthly_limit for c in session.scalars(select(BudgetCategory)).all()}
    total_budget = sum(budgets.values(), Decimal(0))
    budgeted_spend = sum((v for c, v in by_cat.items() if c in budgets), Decimal(0))
    return {
        "month": month, "income": f(income), "spending": f(spending), "net": f(income - spending),
        "savings_rate": f((income - spending) / income) if income > 0 else None,
        "total_budget": f(total_budget), "budget_used": f(budgeted_spend / total_budget) if total_budget > 0 else None,
        "budget_available": f(total_budget - budgeted_spend) if total_budget > 0 else None,
        "categories": sorted([{"category": c, "spent": f(by_cat.get(c, Decimal(0))), "limit": f(budgets.get(c)),
                               "used": f(by_cat.get(c, Decimal(0)) / budgets[c]) if budgets.get(c) else None}
                              for c in set(by_cat) | set(budgets)], key=lambda r: -(r["spent"] or 0)),
        "includes_recurring": True,
    }


@router.get("/report")
def report(month: str | None = None, session: Session = Depends(get_db)):
    month = _month(month or date.today().strftime("%Y-%m"))
    year, mon = int(month[:4]), int(month[5:])
    trend = []
    for back in range(11, -1, -1):
        y, m = divmod(year * 12 + mon - 1 - back, 12)
        key = f"{y}-{m + 1:02d}"
        r = month_report(session, key)
        trend.append({"month": key, "income": r["income"], "spending": r["spending"]})
    return {**month_report(session, month), "trend": trend}


# ------------------------------------------------------------------ goals

class GoalBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    target_amount: Decimal = Field(gt=0)
    current_amount: Decimal = Field(ge=0)
    target_date: date | None = None


def goal_out(g: FinancialGoal) -> dict:
    out = {"id": g.id, "name": g.name, "target_amount": f(g.target_amount), "current_amount": f(g.current_amount),
           "target_date": g.target_date.isoformat() if g.target_date else None, "progress": f(min(g.current_amount / g.target_amount, Decimal(1)))}
    if g.target_date and g.target_date > date.today() and g.current_amount < g.target_amount:
        months = max(1, (g.target_date.year - date.today().year) * 12 + g.target_date.month - date.today().month)
        out["monthly_needed"] = f((g.target_amount - g.current_amount) / months)
    return out


@router.get("/goals")
def goals(session: Session = Depends(get_db)):
    return {"goals": [goal_out(g) for g in session.scalars(select(FinancialGoal)).all()]}


@router.post("/goals")
def add_goal(body: GoalBody, session: Session = Depends(get_db)):
    g = FinancialGoal(**body.model_dump())
    session.add(g)
    session.commit()
    return goal_out(g)


@router.put("/goals/{gid}")
def update_goal(gid: int, body: GoalBody, session: Session = Depends(get_db)):
    g = _get(session, FinancialGoal, gid)
    for k, v in body.model_dump().items():
        setattr(g, k, v)
    session.commit()
    return goal_out(g)


@router.delete("/goals/{gid}")
def delete_goal(gid: int, session: Session = Depends(get_db)):
    session.delete(_get(session, FinancialGoal, gid))
    session.commit()
    return {"deleted": gid}


# ------------------------------------------------------------------ net worth

class BalanceBody(BaseModel):
    side: str = Field(pattern="^(asset|liability)$")
    category: str
    name: str = Field(min_length=1, max_length=120)
    value: Decimal = Field(ge=0)


def _check_category(body: BalanceBody) -> None:
    allowed = ASSET_CATEGORIES if body.side == "asset" else LIABILITY_CATEGORIES
    if body.category not in allowed:
        raise HTTPException(422, f"{body.side} category must be one of {sorted(allowed)}")


def portfolio_value(session: Session) -> float | None:
    from .portfolio import portfolios_summary
    try:
        summary = portfolios_summary(session)
    except Exception:
        return None
    return summary["total_value"] if summary["portfolios"] else None


def net_worth(session: Session, include_portfolios: bool = True) -> dict:
    items = session.scalars(select(BalanceItem).order_by(BalanceItem.side, BalanceItem.category)).all()
    assets = sum((i.value for i in items if i.side == "asset"), Decimal(0))
    liabilities = sum((i.value for i in items if i.side == "liability"), Decimal(0))
    linked = portfolio_value(session) if include_portfolios else None
    total_assets = assets + Decimal(str(linked or 0))
    return {"assets": f(total_assets), "liabilities": f(liabilities), "net_worth": f(total_assets - liabilities),
            "linked_portfolios_value": linked, "items": [{"id": i.id, "side": i.side, "category": i.category, "name": i.name, "value": f(i.value),
                                                           "updated_at": i.updated_at.isoformat() + "Z"} for i in items]}


def record_snapshot(session: Session) -> None:
    nw = net_worth(session)
    row = session.get(NetWorthSnapshot, date.today()) or NetWorthSnapshot(snapshot_date=date.today())
    row.assets, row.liabilities = Decimal(str(nw["assets"])), Decimal(str(nw["liabilities"]))
    session.merge(row)
    session.commit()


@router.get("/networth")
def get_net_worth(session: Session = Depends(get_db)):
    nw = net_worth(session)
    if nw["items"] or nw["linked_portfolios_value"]:
        record_snapshot(session)  # one point per day builds the history
    history = [{"date": s.snapshot_date.isoformat(), "assets": f(s.assets), "liabilities": f(s.liabilities), "net_worth": f(s.assets - s.liabilities)}
               for s in session.scalars(select(NetWorthSnapshot).order_by(NetWorthSnapshot.snapshot_date)).all()]
    return {**nw, "history": history, "formula": "Net worth = total assets (including linked portfolio value) - total liabilities"}


@router.post("/balances")
def add_balance(body: BalanceBody, session: Session = Depends(get_db)):
    _check_category(body)
    b = BalanceItem(**body.model_dump(), updated_at=utcnow())
    session.add(b)
    session.commit()
    record_snapshot(session)
    return {"id": b.id}


@router.put("/balances/{bid}")
def update_balance(bid: int, body: BalanceBody, session: Session = Depends(get_db)):
    _check_category(body)
    b = _get(session, BalanceItem, bid)
    for k, v in body.model_dump().items():
        setattr(b, k, v)
    b.updated_at = utcnow()
    session.commit()
    record_snapshot(session)
    return {"id": b.id}


@router.delete("/balances/{bid}")
def delete_balance(bid: int, session: Session = Depends(get_db)):
    session.delete(_get(session, BalanceItem, bid))
    session.commit()
    record_snapshot(session)
    return {"deleted": bid}


@router.get("/summary")
def summary(session: Session = Depends(get_db)):
    month = date.today().strftime("%Y-%m")
    r = month_report(session, month)
    nw = net_worth(session)
    gs = [goal_out(g) for g in session.scalars(select(FinancialGoal)).all()]
    has_data = bool(nw["items"] or nw["linked_portfolios_value"] or r["income"] or r["spending"] or r["total_budget"] or gs)
    return {"has_data": has_data, "month": month, "net_worth": nw["net_worth"], "assets": nw["assets"], "liabilities": nw["liabilities"],
            "income": r["income"], "spending": r["spending"], "savings_rate": r["savings_rate"], "budget_available": r["budget_available"],
            "budget_used": r["budget_used"], "goals": gs}
