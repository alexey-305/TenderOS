"""
Email-дайджест уведомлений (правки пользователя, раздел 3). См. полное
обоснование правил остановки/запуска для каждого из трёх типов в докстринге
app/services/notifications.py.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import (
    Account,
    Notification,
    NotificationChannel,
    ProcedureType,
    SavedTender,
    Tender,
    TenderLaw,
    TenderProtocol,
    User,
    WorkboardStatus,
)
from app.services.email import EmailServiceUnavailableError
from app.services.notifications import (
    build_digest,
    collect_reminders_for_account,
    compute_contract_deadline,
    send_digest_for_account,
    should_send_digest_now,
)


def _tender(**overrides) -> Tender:
    defaults = dict(
        registry_number=f"TEST-NOTIFY-{uuid.uuid4().hex[:10]}",
        title="Закупка",
        subject="Закупка",
        law=TenderLaw.FZ_44,
    )
    defaults.update(overrides)
    return Tender(**defaults)


def _protocol(tender_id, *, published_at) -> TenderProtocol:
    return TenderProtocol(tender_id=tender_id, protocol_type="final", published_at=published_at)


# --- compute_contract_deadline -------------------------------------------------

def test_contract_deadline_is_none_without_published_protocol():
    tender = _tender(law=TenderLaw.FZ_223, procedure_type=ProcedureType.ELECTRONIC_AUCTION)
    assert compute_contract_deadline(tender, None) is None


@pytest.mark.parametrize(
    "procedure_type",
    [
        ProcedureType.ELECTRONIC_AUCTION,
        ProcedureType.OPEN_TENDER,
        ProcedureType.REQUEST_FOR_QUOTATIONS,
        ProcedureType.REQUEST_FOR_PROPOSALS,
    ],
)
def test_223_competitive_contract_deadline_is_twenty_calendar_days(procedure_type):
    tender = _tender(law=TenderLaw.FZ_223, procedure_type=procedure_type)
    published = datetime(2026, 12, 1, tzinfo=timezone.utc)
    protocol = _protocol(uuid.uuid4(), published_at=published)
    assert compute_contract_deadline(tender, protocol) == date(2026, 12, 21)


def test_223_single_supplier_has_no_generic_contract_deadline():
    tender = _tender(law=TenderLaw.FZ_223, procedure_type=ProcedureType.SINGLE_SUPPLIER)
    published = datetime(2026, 12, 1, tzinfo=timezone.utc)
    protocol = _protocol(uuid.uuid4(), published_at=published)
    assert compute_contract_deadline(tender, protocol) is None


@pytest.mark.parametrize(
    "procedure_type",
    [ProcedureType.ELECTRONIC_AUCTION, ProcedureType.REQUEST_FOR_QUOTATIONS],
)
def test_44fz_contract_deadline_requires_actual_contract_draft_publication(procedure_type):
    tender = _tender(law=TenderLaw.FZ_44, procedure_type=procedure_type)
    published = datetime(2026, 12, 1, tzinfo=timezone.utc)
    protocol = _protocol(uuid.uuid4(), published_at=published)
    assert compute_contract_deadline(tender, protocol) is None


# --- build_digest ---------------------------------------------------------


def test_build_digest_uses_correct_case_for_task_count():
    from app.services.notifications import ReminderItem

    tender = _tender()
    tender.id = uuid.uuid4()
    one_item = [ReminderItem(kind="application", saved_tender_id=uuid.uuid4(), tender=tender, deadline=None)]
    subject, _ = build_digest(one_item)
    assert "1 задачей" in subject

    two_items = one_item + [ReminderItem(kind="auction", saved_tender_id=uuid.uuid4(), tender=tender, deadline=None)]
    subject2, _ = build_digest(two_items)
    assert "2 задачами" in subject2


def test_build_digest_includes_direct_tender_link():
    from app.services.notifications import ReminderItem

    tender = _tender()
    tender.id = uuid.uuid4()
    items = [ReminderItem(kind="contract", saved_tender_id=uuid.uuid4(), tender=tender, deadline=date(2026, 12, 5))]
    _, body = build_digest(items)
    assert f"?tender={tender.id}" in body
    assert "05.12.2026" in body


# --- should_send_digest_now ------------------------------------------------


def _account(**overrides) -> Account:
    defaults = dict(name="Тест", notifications_enabled=True, notification_time="09:00", notification_frequency_days=1)
    defaults.update(overrides)
    return Account(**defaults)


def test_should_not_send_when_notifications_disabled():
    account = _account(notifications_enabled=False)
    now = datetime(2026, 12, 1, 9, 5, tzinfo=timezone.utc) + timedelta(hours=3)  # 09:05 MSK
    assert should_send_digest_now(account, now) is False


def test_should_send_within_configured_time_bucket():
    account = _account(notification_time="09:00")
    # 09:05 МСК — тот же 10-минутный бакет, что и 09:00.
    now_msk_0905 = datetime(2026, 12, 1, 6, 5, tzinfo=timezone.utc)  # UTC+3 => 09:05 MSK
    assert should_send_digest_now(account, now_msk_0905) is True


def test_should_not_send_outside_configured_time_bucket():
    account = _account(notification_time="09:00")
    now_msk_1000 = datetime(2026, 12, 1, 7, 0, tzinfo=timezone.utc)  # 10:00 MSK
    assert should_send_digest_now(account, now_msk_1000) is False


def test_should_not_send_twice_within_frequency_window():
    account = _account(notification_time="09:00", notification_frequency_days=3)
    now_msk_0905 = datetime(2026, 12, 4, 6, 5, tzinfo=timezone.utc)  # 09:05 MSK, 3 дня спустя
    account.last_digest_sent_at = datetime(2026, 12, 2, 6, 0, tzinfo=timezone.utc)  # отправлено 2 дня назад
    assert should_send_digest_now(account, now_msk_0905) is False  # ещё не прошло 3 дня


def test_should_send_after_frequency_window_elapsed():
    account = _account(notification_time="09:00", notification_frequency_days=3)
    now_msk_0905 = datetime(2026, 12, 5, 6, 5, tzinfo=timezone.utc)  # 09:05 MSK, 3 дня спустя
    account.last_digest_sent_at = datetime(2026, 12, 2, 6, 0, tzinfo=timezone.utc)
    assert should_send_digest_now(account, now_msk_0905) is True


def test_daily_digest_uses_moscow_calendar_date_not_utc_date():
    account = _account(notification_time="02:00", notification_frequency_days=1)
    # Последнее письмо: 1 декабря, 02:00 МСК. Сейчас 2 декабря, 02:05 МСК,
    # но по UTC дата всё ещё 1 декабря.
    account.last_digest_sent_at = datetime(2026, 11, 30, 23, 0, tzinfo=timezone.utc)
    now_msk_0205 = datetime(2026, 12, 1, 23, 5, tzinfo=timezone.utc)
    assert should_send_digest_now(account, now_msk_0205) is True


# --- collect_reminders_for_account (реальный Postgres) ---------------------


@pytest.mark.asyncio
async def test_preparing_bid_is_included_regardless_of_deadline(db_session):
    account = Account(name="Тест-уведомления-1")
    db_session.add(account)
    await db_session.flush()

    past_deadline = datetime.now(timezone.utc) - timedelta(days=5)
    tender = _tender(submission_end_date=past_deadline)
    db_session.add(tender)
    await db_session.flush()

    saved = SavedTender(account_id=account.id, tender_id=tender.id, status=WorkboardStatus.PREPARING_BID)
    db_session.add(saved)
    await db_session.flush()

    items = await collect_reminders_for_account(db_session, account.id)
    assert len(items) == 1
    assert items[0].kind == "application"


@pytest.mark.asyncio
async def test_submitted_is_excluded_after_procedure_date_passed(db_session):
    account = Account(name="Тест-уведомления-2")
    db_session.add(account)
    await db_session.flush()

    past_procedure = datetime.now(timezone.utc) - timedelta(hours=2)
    tender = _tender(procedure_date=past_procedure)
    db_session.add(tender)
    await db_session.flush()

    saved = SavedTender(account_id=account.id, tender_id=tender.id, status=WorkboardStatus.SUBMITTED)
    db_session.add(saved)
    await db_session.flush()

    items = await collect_reminders_for_account(db_session, account.id)
    assert items == []  # правило явно описано в ТЗ: прекращаем после наступления даты процедуры


@pytest.mark.asyncio
async def test_submitted_is_included_before_procedure_date(db_session):
    account = Account(name="Тест-уведомления-2b")
    db_session.add(account)
    await db_session.flush()

    future_procedure = datetime.now(timezone.utc) + timedelta(hours=2)
    tender = _tender(procedure_date=future_procedure)
    db_session.add(tender)
    await db_session.flush()

    saved = SavedTender(account_id=account.id, tender_id=tender.id, status=WorkboardStatus.SUBMITTED)
    db_session.add(saved)
    await db_session.flush()

    items = await collect_reminders_for_account(db_session, account.id)
    assert len(items) == 1
    assert items[0].kind == "auction"


@pytest.mark.asyncio
async def test_won_without_protocol_is_honestly_excluded(db_session):
    account = Account(name="Тест-уведомления-3")
    db_session.add(account)
    await db_session.flush()

    tender = _tender()
    db_session.add(tender)
    await db_session.flush()

    saved = SavedTender(account_id=account.id, tender_id=tender.id, status=WorkboardStatus.WON)
    db_session.add(saved)
    await db_session.flush()

    items = await collect_reminders_for_account(db_session, account.id)
    assert items == []  # протокол не опубликован — срок неизвестен, не придумываем


@pytest.mark.asyncio
async def test_won_223_competitive_with_final_protocol_gets_legal_deadline(db_session):
    account = Account(name="Тест-уведомления-4")
    db_session.add(account)
    await db_session.flush()

    tender = _tender(law=TenderLaw.FZ_223, procedure_type=ProcedureType.ELECTRONIC_AUCTION)
    db_session.add(tender)
    await db_session.flush()

    published = datetime.now(timezone.utc) - timedelta(days=1)
    db_session.add(_protocol(tender.id, published_at=published))
    saved = SavedTender(account_id=account.id, tender_id=tender.id, status=WorkboardStatus.WON)
    db_session.add(saved)
    await db_session.flush()

    items = await collect_reminders_for_account(db_session, account.id)
    assert len(items) == 1
    assert items[0].kind == "contract"
    assert items[0].deadline == (published.date() + timedelta(days=20))


@pytest.mark.asyncio
async def test_won_tender_with_cancelled_final_protocol_has_no_contract_reminder(db_session):
    account = Account(name="Тест отменённого протокола")
    db_session.add(account)
    await db_session.flush()

    tender = _tender(law=TenderLaw.FZ_223, procedure_type=ProcedureType.ELECTRONIC_AUCTION)
    db_session.add(tender)
    await db_session.flush()

    published = datetime.now(timezone.utc) - timedelta(days=1)
    db_session.add_all([
        TenderProtocol(
            tender_id=tender.id,
            protocol_type="final",
            protocol_number="FINAL-123",
            published_at=published,
        ),
        TenderProtocol(
            tender_id=tender.id,
            protocol_type="cancellation",
            protocol_number="FINAL-123",
            published_at=published + timedelta(hours=2),
            cancellation_reason="Протокол отменён заказчиком",
        ),
    ])
    db_session.add(SavedTender(account_id=account.id, tender_id=tender.id, status=WorkboardStatus.WON))
    await db_session.flush()

    items = await collect_reminders_for_account(db_session, account.id)
    assert items == []


@pytest.mark.asyncio
async def test_analysis_and_approval_statuses_are_not_reminded(db_session):
    # Только PREPARING_BID/SUBMITTED/WON порождают напоминания — ANALYSIS и
    # APPROVAL явно не упомянуты в тексте правок как источник email-уведомлений.
    account = Account(name="Тест-уведомления-6")
    db_session.add(account)
    await db_session.flush()

    for status in (WorkboardStatus.ANALYSIS, WorkboardStatus.APPROVAL):
        tender = _tender()
        db_session.add(tender)
        await db_session.flush()
        db_session.add(SavedTender(account_id=account.id, tender_id=tender.id, status=status))
    await db_session.flush()

    items = await collect_reminders_for_account(db_session, account.id)
    assert items == []


@pytest.mark.asyncio
async def test_send_digest_falls_back_to_internal_notification_without_smtp(db_session, monkeypatch):
    """
    Без настроенного SMTP (как в этой песочнице и, скорее всего, на машине
    пользователя без .env-записей SMTP_*) send_email честно поднимает
    EmailServiceUnavailableError — send_digest_for_account обязан не падать,
    а создать внутреннее уведомление вместо письма (та же дисциплина, что и в
    app/services/search_monitoring.py).
    """
    account = Account(name="Тест-уведомления-5", notifications_enabled=True)
    db_session.add(account)
    await db_session.flush()

    tender = _tender(submission_end_date=datetime.now(timezone.utc) + timedelta(days=1))
    db_session.add(tender)
    await db_session.flush()
    saved = SavedTender(account_id=account.id, tender_id=tender.id, status=WorkboardStatus.PREPARING_BID)
    db_session.add(saved)

    user = User(email=f"notify-{uuid.uuid4().hex[:8]}@example.com", hashed_password="x")
    db_session.add(user)
    await db_session.flush()

    from app.models import AccountMember

    db_session.add(AccountMember(account_id=account.id, user_id=user.id))
    await db_session.flush()

    sent = await send_digest_for_account(db_session, account, datetime.now(timezone.utc))
    assert sent == 1

    notifications = (
        await db_session.execute(select(Notification).where(Notification.account_id == account.id))
    ).scalars().all()
    assert len(notifications) == 1
    assert notifications[0].channel == NotificationChannel.INTERNAL  # честный fallback, не EMAIL
    assert account.last_digest_sent_at is not None



@pytest.mark.asyncio
async def test_notification_api_is_scoped_to_account_and_user(db_session):
    from app.deps import get_current_account_membership
    from app.models import AccountMember, AccountRole

    account_a = Account(name="Notifications account A")
    account_b = Account(name="Notifications account B")
    db_session.add_all([account_a, account_b])
    await db_session.flush()

    user_a = User(email=f"notifications-a-{uuid.uuid4().hex[:8]}@example.com", hashed_password="x")
    user_b = User(email=f"notifications-b-{uuid.uuid4().hex[:8]}@example.com", hashed_password="x")
    db_session.add_all([user_a, user_b])
    await db_session.flush()
    member_a = AccountMember(account_id=account_a.id, user_id=user_a.id, role=AccountRole.OWNER)
    member_b = AccountMember(account_id=account_b.id, user_id=user_b.id, role=AccountRole.OWNER)
    db_session.add_all([member_a, member_b])
    await db_session.flush()

    own = Notification(
        account_id=account_a.id, user_id=user_a.id,
        channel=NotificationChannel.INTERNAL, title="Моё уведомление",
    )
    foreign = Notification(
        account_id=account_b.id, user_id=user_b.id,
        channel=NotificationChannel.INTERNAL, title="Чужое уведомление",
    )
    db_session.add_all([own, foreign])
    await db_session.commit()

    from app.database import get_db
    from app.deps import get_current_account_membership
    from app.main import app
    from httpx import ASGITransport, AsyncClient

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_account_membership] = lambda: (user_a, account_a, member_a)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/api/notifications")
            count = await client.get("/api/notifications/unread-count")
            forbidden = await client.patch(f"/api/notifications/{foreign.id}/read")
            marked = await client.patch(f"/api/notifications/{own.id}/read")
        assert response.status_code == 200
        assert [row["id"] for row in response.json()] == [str(own.id)]
        assert count.json()["count"] == 1
        assert forbidden.status_code == 404
        assert marked.status_code == 200
        assert marked.json()["is_read"] is True
    finally:
        app.dependency_overrides.clear()



@pytest.mark.asyncio
async def test_submitted_without_procedure_date_does_not_create_auction_reminder(db_session):
    account = Account(name="Тест без даты аукциона")
    db_session.add(account)
    await db_session.flush()
    tender = _tender(procedure_date=None)
    db_session.add(tender)
    await db_session.flush()
    db_session.add(SavedTender(account_id=account.id, tender_id=tender.id, status=WorkboardStatus.SUBMITTED))
    await db_session.flush()

    assert await collect_reminders_for_account(db_session, account.id) == []



def test_contract_digest_mentions_223_fz_deadline_basis():
    from app.services.notifications import ReminderItem

    tender = _tender(law=TenderLaw.FZ_223, procedure_type=ProcedureType.ELECTRONIC_AUCTION)
    tender.id = uuid.uuid4()
    item = ReminderItem(
        kind="contract",
        saved_tender_id=uuid.uuid4(),
        tender=tender,
        deadline=date(2026, 12, 21),
        deadline_has_time=False,
        deadline_note="ч. 15 ст. 3.2 223-ФЗ",
    )
    _, body = build_digest([item])
    assert "21.12.2026" in body
    assert "ч. 15 ст. 3.2 223-ФЗ" in body



@pytest.mark.asyncio
async def test_won_44fz_without_contract_draft_timestamp_has_no_false_deadline(db_session):
    account = Account(name="Тест 44-ФЗ без даты проекта")
    db_session.add(account)
    await db_session.flush()

    tender = _tender(law=TenderLaw.FZ_44, procedure_type=ProcedureType.ELECTRONIC_AUCTION)
    db_session.add(tender)
    await db_session.flush()

    db_session.add(_protocol(tender.id, published_at=datetime.now(timezone.utc) - timedelta(days=1)))
    db_session.add(SavedTender(account_id=account.id, tender_id=tender.id, status=WorkboardStatus.WON))
    await db_session.flush()

    assert await collect_reminders_for_account(db_session, account.id) == []



def test_223_contract_deadline_uses_moscow_calendar_date():
    tender = _tender(law=TenderLaw.FZ_223, procedure_type=ProcedureType.ELECTRONIC_AUCTION)
    # 22:30 UTC is already the next calendar day in Moscow (01:30 MSK).
    published = datetime(2026, 12, 1, 22, 30, tzinfo=timezone.utc)
    protocol = _protocol(uuid.uuid4(), published_at=published)
    assert compute_contract_deadline(tender, protocol) == date(2026, 12, 22)
