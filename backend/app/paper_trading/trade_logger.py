"""Append-only audit records: activity log and risk events."""
from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from ..fin_models import utcnow
from .models import PaperAgentLog, PaperRiskEvent

log = logging.getLogger("paper_trading")

CATEGORIES = ("agent", "scan", "analysis", "ai", "signal", "risk", "order", "fill", "position", "exit", "performance", "error")


def activity(session: Session, category: str, message: str, ticker: str | None = None, level: str = "info",
             account_id: int | None = None, data: dict | None = None, commit: bool = True) -> None:
    session.add(PaperAgentLog(account_id=account_id, ts=utcnow(), category=category, level=level, ticker=ticker,
                              message=message, data_json=json.dumps(data or {}, default=str)))
    if commit:
        session.commit()
    (log.warning if level in ("warning", "error") else log.info)("[%s] %s%s", category, f"{ticker}: " if ticker else "", message)


def risk_event(session: Session, kind: str, message: str, account_id: int | None, ticker: str | None = None,
               severity: str = "warning", data: dict | None = None, commit: bool = True) -> None:
    session.add(PaperRiskEvent(account_id=account_id, ts=utcnow(), kind=kind, severity=severity, ticker=ticker,
                               message=message, data_json=json.dumps(data or {}, default=str)))
    activity(session, "risk", message, ticker, "warning" if severity != "critical" else "error", account_id, data, commit)
