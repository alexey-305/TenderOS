"""
Реальный тест мониторинга поисковых шаблонов (п.8/10 ТЗ) против настоящего
Postgres — не мок. Сценарий:

1. Шаблон запускается первый раз (last_run_at is None) при уже существующей
   в базе подходящей закупке -> совпадение учитывается в last_found_count,
   но уведомление НЕ создаётся (иначе пользователь получил бы спам про
   закупки, которые для него не новые).
2. Появляется вторая подходящая закупка (created_at позже первого прогона).
   Второй прогон того же шаблона -> уведомление создаётся ровно для новой
   закупки и ровно для каждого участника аккаунта, старая не триггерит
   повторно.
3. Закупка, не проходящая фильтр (другой регион), не влияет ни на счётчик,
   ни на уведомления.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import (
    Account,
    AccountMember,
    ChangeKind,
    AccountRole,
    Notification,
    SearchTemplate,
    Tender,
    TenderChange,
    TenderDocument,
    TenderLaw,
    User,
)
from app.security import hash_password
import app.services.search_monitoring as search_monitoring
from app.services.search_index import IndexUnavailableError
from app.services.search_monitoring import run_template_monitoring

REGION = "Саратовская область"


async def _make_account_with_member(session) -> tuple[Account, User]:
    account = Account(name="ООО Ромашка")
    session.add(account)
    await session.flush()

    user = User(email=f"member-{account.id}@example.com", hashed_password=hash_password("x"))
    session.add(user)
    await session.flush()

    session.add(AccountMember(account_id=account.id, user_id=user.id, role=AccountRole.OWNER))
    await session.flush()
    return account, user


async def _make_tender(session, *, registry_number: str, region: str, created_at: datetime) -> Tender:
    tender = Tender(
        registry_number=registry_number,
        title="Поставка оборудования",
        subject="Поставка компьютерного оборудования",
        law=TenderLaw.FZ_44,
        region=region,
    )
    session.add(tender)
    await session.flush()
    # created_at выставлен default'ом при flush — переопределяем явно через UPDATE,
    # чтобы детерминированно смоделировать "старую" и "новую" закупку.
    tender.created_at = created_at
    await session.flush()
    return tender


@pytest.mark.asyncio
async def test_first_run_counts_but_does_not_notify(db_session):
    account, _user = await _make_account_with_member(db_session)
    await _make_tender(
        db_session,
        registry_number="TEST-MON-0000000001",
        region=REGION,
        created_at=datetime.now(timezone.utc) - timedelta(days=1),
    )

    template = SearchTemplate(account_id=account.id, name="Саратов", filters={"region": REGION})
    db_session.add(template)
    await db_session.flush()

    result = await run_template_monitoring(db_session, template)

    assert result.total_matches == 1
    assert result.new_matches == 0
    assert result.notifications_created == 0
    assert template.last_run_at is not None
    assert template.last_found_count == 1

    notifications = (
        await db_session.execute(select(Notification).where(Notification.account_id == account.id))
    ).scalars().all()
    assert notifications == []


@pytest.mark.asyncio
async def test_second_run_notifies_only_about_new_match(db_session):
    account, user = await _make_account_with_member(db_session)
    await _make_tender(
        db_session,
        registry_number="TEST-MON-0000000002",
        region=REGION,
        created_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    # закупка другого региона — не должна учитываться вовсе
    await _make_tender(
        db_session,
        registry_number="TEST-MON-0000000003",
        region="Москва",
        created_at=datetime.now(timezone.utc) - timedelta(days=1),
    )

    template = SearchTemplate(account_id=account.id, name="Саратов", filters={"region": REGION})
    db_session.add(template)
    await db_session.flush()

    first = await run_template_monitoring(db_session, template)
    assert first.total_matches == 1
    assert first.notifications_created == 0

    new_tender = await _make_tender(
        db_session,
        registry_number="TEST-MON-0000000004",
        region=REGION,
        created_at=datetime.now(timezone.utc) + timedelta(seconds=5),
    )

    second = await run_template_monitoring(db_session, template)

    assert second.total_matches == 2
    assert second.new_matches == 1
    assert second.notifications_created == 1
    assert template.last_found_count == 2

    notifications = (
        await db_session.execute(select(Notification).where(Notification.account_id == account.id))
    ).scalars().all()
    assert len(notifications) == 1
    assert notifications[0].user_id == user.id
    assert notifications[0].related_tender_id == new_tender.id
    assert notifications[0].channel.value == "internal"



@pytest.mark.asyncio
async def test_second_run_notifies_when_existing_matching_tender_changes(db_session):
    account, user = await _make_account_with_member(db_session)
    tender = await _make_tender(
        db_session,
        registry_number="TEST-MON-CHANGED-0001",
        region=REGION,
        created_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    template = SearchTemplate(account_id=account.id, name="Саратов", filters={"region": REGION})
    db_session.add(template)
    await db_session.flush()

    first = await run_template_monitoring(db_session, template)
    assert first.new_matches == 0
    assert first.changed_matches == 0
    assert first.notifications_created == 0

    db_session.add(TenderChange(
        tender_id=tender.id,
        kind=ChangeKind.FIELD_UPDATED,
        field_name="nmck",
        old_value="100000",
        new_value="120000",
        detected_at=template.last_run_at + timedelta(seconds=1),
    ))
    await db_session.flush()

    second = await run_template_monitoring(db_session, template)
    assert second.new_matches == 0
    assert second.changed_matches == 1
    assert second.notifications_created == 1

    notifications = (
        await db_session.execute(select(Notification).where(Notification.account_id == account.id))
    ).scalars().all()
    assert len(notifications) == 1
    assert notifications[0].user_id == user.id
    assert "Изменена закупка" in notifications[0].title
    assert "НМЦК" in notifications[0].body



@pytest.mark.asyncio
async def test_postgres_fallback_searches_current_document_text_and_applies_exclusions(db_session, monkeypatch):
    included = await _make_tender(
        db_session,
        registry_number="TEST-MON-DOC-0001",
        region=REGION,
        created_at=datetime.now(timezone.utc),
    )
    excluded = await _make_tender(
        db_session,
        registry_number="TEST-MON-DOC-0002",
        region=REGION,
        created_at=datetime.now(timezone.utc),
    )
    db_session.add_all([
        TenderDocument(
            tender_id=included.id,
            file_name="ТЗ.pdf",
            file_url="https://example.test/1.pdf",
            is_indexed=True,
            is_current=True,
            extracted_text="Насосы промышленного назначения",
        ),
        TenderDocument(
            tender_id=excluded.id,
            file_name="ТЗ.pdf",
            file_url="https://example.test/2.pdf",
            is_indexed=True,
            is_current=True,
            extracted_text="Насосы и компрессоры",
        ),
    ])
    await db_session.flush()

    async def unavailable(_filters):
        raise IndexUnavailableError("OpenSearch is unavailable")

    monkeypatch.setattr(search_monitoring, "search_template_ids", unavailable)
    results = await search_monitoring.find_template_tenders(
        db_session,
        {
            "include_terms": ["насосы"],
            "exclude_terms": ["компрессоры"],
            "match_mode": "all",
            "regions": [REGION],
        },
    )
    assert [item.id for item in results] == [included.id]



@pytest.mark.asyncio
async def test_empty_opensearch_result_falls_back_to_postgres_document_text(db_session, monkeypatch):
    tender = await _make_tender(
        db_session,
        registry_number="TEST-MON-EMPTY-INDEX-0001",
        region=REGION,
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(TenderDocument(
        tender_id=tender.id,
        file_name="ТЗ.pdf",
        file_url="https://example.test/empty-index.pdf",
        is_indexed=True,
        is_current=True,
        extracted_text="Насосное оборудование промышленное",
    ))
    await db_session.flush()

    async def empty_index(_filters):
        return []

    monkeypatch.setattr(search_monitoring, "search_template_ids", empty_index)
    results = await search_monitoring.find_template_tenders(
        db_session,
        {"include_terms": ["насосное оборудование"], "regions": [REGION]},
    )
    assert [item.id for item in results] == [tender.id]


@pytest.mark.asyncio
async def test_profile_monitor_deduplicates_a_change_alert_already_sent_by_direct_watch(db_session):
    from app.services.watch_notifications import WATCH_NOTIFICATION_TITLE

    account, user = await _make_account_with_member(db_session)
    tender = await _make_tender(
        db_session,
        registry_number="TEST-MON-WATCH-DEDUP-0001",
        region=REGION,
        created_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    template = SearchTemplate(account_id=account.id, name="Саратов", filters={"region": REGION})
    db_session.add(template)
    await db_session.flush()

    first = await run_template_monitoring(db_session, template)
    assert first.notifications_created == 0

    change_time = template.last_run_at + timedelta(seconds=1)
    db_session.add(TenderChange(
        tender_id=tender.id,
        kind=ChangeKind.FIELD_UPDATED,
        field_name="nmck",
        old_value="100000",
        new_value="120000",
        detected_at=change_time,
    ))
    await db_session.flush()
    db_session.add(Notification(
        account_id=account.id,
        user_id=user.id,
        title=WATCH_NOTIFICATION_TITLE,
        body="Обновлены сведения: начальная цена",
        related_tender_id=tender.id,
        created_at=change_time + timedelta(seconds=1),
    ))
    await db_session.flush()

    second = await run_template_monitoring(db_session, template)

    assert second.changed_matches == 1
    assert second.notifications_created == 0
