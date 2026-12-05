from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import (
    Account,
    AccountMember,
    ChangeKind,
    Notification,
    SavedTender,
    Tender,
    TenderChange,
    TenderFavorite,
    TenderLaw,
    User,
    WorkboardStatus,
)
from app.services.watch_notifications import (
    WATCH_NOTIFICATION_TITLE,
    run_watched_tender_change_notifications,
)


@pytest.mark.asyncio
async def test_favorite_and_workboard_watch_create_one_change_notification(db_session):
    account = Account(name="Тест отслеживания изменений")
    user = User(email=f"watch-{uuid.uuid4().hex[:8]}@example.test", hashed_password="hash")
    db_session.add_all([account, user])
    await db_session.flush()
    db_session.add(AccountMember(account_id=account.id, user_id=user.id))

    tender = Tender(
        registry_number=f"WATCH-{uuid.uuid4().hex[:8]}",
        title="Поставка насосов",
        subject="Поставка насосов",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    watch_started = datetime.now(timezone.utc) - timedelta(days=2)
    db_session.add_all([
        TenderFavorite(account_id=account.id, tender_id=tender.id, created_at=watch_started),
        SavedTender(
            account_id=account.id,
            tender_id=tender.id,
            status=WorkboardStatus.ANALYSIS,
            created_at=watch_started,
        ),
        TenderChange(
            tender_id=tender.id,
            kind=ChangeKind.FIELD_UPDATED,
            field_name="nmck",
            old_value="100000",
            new_value="120000",
            detected_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        ),
    ])
    await db_session.flush()

    created = await run_watched_tender_change_notifications(db_session)
    await db_session.flush()
    rows = (
        await db_session.execute(
            select(Notification).where(
                Notification.account_id == account.id,
                Notification.related_tender_id == tender.id,
                Notification.title == WATCH_NOTIFICATION_TITLE,
            )
        )
    ).scalars().all()

    assert created == 1
    assert len(rows) == 1
    assert "начальная цена" in rows[0].body

    repeated = await run_watched_tender_change_notifications(db_session)
    assert repeated == 0


@pytest.mark.asyncio
async def test_changes_before_watch_started_do_not_create_notifications(db_session):
    account = Account(name="Тест без старых уведомлений")
    user = User(email=f"watch-old-{uuid.uuid4().hex[:8]}@example.test", hashed_password="hash")
    db_session.add_all([account, user])
    await db_session.flush()
    db_session.add(AccountMember(account_id=account.id, user_id=user.id))

    tender = Tender(
        registry_number=f"WATCH-OLD-{uuid.uuid4().hex[:8]}",
        title="Поставка оборудования",
        subject="Поставка оборудования",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    watch_started = datetime.now(timezone.utc) - timedelta(hours=1)
    db_session.add_all([
        TenderFavorite(account_id=account.id, tender_id=tender.id, created_at=watch_started),
        TenderChange(
            tender_id=tender.id,
            kind=ChangeKind.FIELD_UPDATED,
            field_name="nmck",
            old_value="100000",
            new_value="120000",
            detected_at=watch_started - timedelta(minutes=5),
        ),
    ])
    await db_session.flush()

    assert await run_watched_tender_change_notifications(db_session) == 0


@pytest.mark.asyncio
async def test_profile_change_notification_prevents_duplicate_watch_alert(db_session):
    account = Account(name="Тест дедупликации уведомлений")
    user = User(email=f"watch-dedupe-{uuid.uuid4().hex[:8]}@example.test", hashed_password="hash")
    db_session.add_all([account, user])
    await db_session.flush()
    db_session.add(AccountMember(account_id=account.id, user_id=user.id))

    tender = Tender(
        registry_number=f"WATCH-DEDUPE-{uuid.uuid4().hex[:8]}",
        title="Поставка оборудования",
        subject="Поставка оборудования",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    watch_started = datetime.now(timezone.utc) - timedelta(days=1)
    change_time = datetime.now(timezone.utc) - timedelta(minutes=5)
    db_session.add_all([
        TenderFavorite(account_id=account.id, tender_id=tender.id, created_at=watch_started),
        TenderChange(
            tender_id=tender.id,
            kind=ChangeKind.FIELD_UPDATED,
            field_name="nmck",
            old_value="100000",
            new_value="120000",
            detected_at=change_time,
        ),
        Notification(
            account_id=account.id,
            user_id=user.id,
            title="Изменена закупка по шаблону «Насосы»",
            body="Обновлены сведения: НМЦК",
            related_tender_id=tender.id,
            created_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        ),
    ])
    await db_session.flush()

    assert await run_watched_tender_change_notifications(db_session) == 0
