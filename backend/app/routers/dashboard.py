from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..analytics import company_table, dashboard_metrics, drift_all, get_settings
from ..db import get_db
from ..models import Company, EarningsCall, Notification, Transcript
from ..services import call_brief, notification_payload

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
def get_dashboard(session: Session = Depends(get_db)):
    settings = get_settings(session)
    drift = [row for row in drift_all(session, settings["drift_threshold"]) if row["threshold_met"]]
    recent_rows = session.execute(
        select(EarningsCall, Company, Transcript)
        .join(Company, Company.id == EarningsCall.company_id)
        .join(Transcript, Transcript.earnings_call_id == EarningsCall.id)
        .where(Company.is_benchmark.is_(False))
        .order_by(EarningsCall.earnings_date.desc())
        .limit(6)
    ).all()
    unread = session.scalar(
        select(func.count(Notification.id)).where(Notification.read_status.is_(False))
    ) or 0
    return {
        "metrics": dashboard_metrics(session),
        "companies": company_table(session, settings["drift_threshold"]),
        "drift_alerts": drift[:5],
        "recent_calls": [call_brief(call, company, transcript) for call, company, transcript in recent_rows],
        "unread_notifications": unread,
        "settings": settings,
    }
