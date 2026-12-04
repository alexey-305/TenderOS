"""In-app notifications, always scoped to the current account and user."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import get_current_account_membership
from app.models import Notification, User, Account, AccountMember
from app.schemas import NotificationOut

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("", response_model=list[NotificationOut])
async def list_notifications(
    unread_only: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
    current: tuple[User, Account, AccountMember] = Depends(get_current_account_membership),
):
    user, account, _membership = current
    stmt = (
        select(Notification)
        .where(Notification.account_id == account.id, Notification.user_id == user.id)
        .order_by(Notification.created_at.desc())
        .limit(100)
    )
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    return (await db.execute(stmt)).scalars().all()


@router.get("/unread-count")
async def unread_notification_count(
    db: AsyncSession = Depends(get_db),
    current: tuple[User, Account, AccountMember] = Depends(get_current_account_membership),
):
    user, account, _membership = current
    count = await db.scalar(
        select(func.count(Notification.id)).where(
            Notification.account_id == account.id,
            Notification.user_id == user.id,
            Notification.is_read.is_(False),
        )
    )
    return {"count": int(count or 0)}


@router.patch("/{notification_id}/read", response_model=NotificationOut)
async def mark_notification_read(
    notification_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current: tuple[User, Account, AccountMember] = Depends(get_current_account_membership),
):
    user, account, _membership = current
    result = await db.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.account_id == account.id,
            Notification.user_id == user.id,
        )
    )
    notification = result.scalar_one_or_none()
    if notification is None:
        raise HTTPException(status_code=404, detail="Уведомление не найдено")
    notification.is_read = True
    await db.commit()
    await db.refresh(notification)
    return notification


@router.post("/read-all")
async def mark_all_notifications_read(
    db: AsyncSession = Depends(get_db),
    current: tuple[User, Account, AccountMember] = Depends(get_current_account_membership),
):
    user, account, _membership = current
    result = await db.execute(
        update(Notification)
        .where(
            Notification.account_id == account.id,
            Notification.user_id == user.id,
            Notification.is_read.is_(False),
        )
        .values(is_read=True)
    )
    await db.commit()
    return {"updated": result.rowcount or 0}
