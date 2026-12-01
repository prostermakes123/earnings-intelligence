from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Notification
from ..pipeline import get_local_user
from ..services import notification_payload

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


class ReadRequest(BaseModel):
    read: bool = True


@router.get("")
def list_notifications(
    unread_only: bool = False,
    limit: int = 50,
    session: Session = Depends(get_db),
):
    user = get_local_user(session)
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        stmt = stmt.where(Notification.read_status.is_(False))
    rows = session.scalars(stmt.order_by(Notification.created_at.desc()).limit(min(limit, 200))).all()
    return {
        "notifications": [notification_payload(row) for row in rows],
        "unread": sum(1 for row in rows if not row.read_status),
    }


@router.patch("/{notification_id}")
def update_notification(notification_id: int, payload: ReadRequest, session: Session = Depends(get_db)):
    row = session.get(Notification, notification_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    row.read_status = payload.read
    session.commit()
    return notification_payload(row)


@router.post("/read-all")
def read_all(session: Session = Depends(get_db)):
    user = get_local_user(session)
    rows = session.scalars(
        select(Notification).where(Notification.user_id == user.id, Notification.read_status.is_(False))
    ).all()
    for row in rows:
        row.read_status = True
    session.commit()
    return {"updated": len(rows)}


@router.delete("/{notification_id}")
def delete_notification(notification_id: int, session: Session = Depends(get_db)):
    row = session.get(Notification, notification_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    session.delete(row)
    session.commit()
    return {"deleted": notification_id}
