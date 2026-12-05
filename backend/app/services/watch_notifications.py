"""Notifications for material changes in independently watched tenders.

A tender is watched when it is in an account's favorites or on its workboard.
This is deliberately independent of saved search profiles: users can follow a
specific procurement even when it matches none of their search keys.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import (
    AccountMember,
    Notification,
    NotificationChannel,
    SavedTender,
    Tender,
    TenderChange,
    TenderFavorite,
)

WATCH_NOTIFICATION_TITLE = "Изменения отслеживаемой закупки"

_FIELD_LABELS = {
    "nmck": "начальная цена",
    "submission_start_date": "начало подачи заявок",
    "submission_end_date": "срок подачи заявок",
    "procedure_date": "дата процедуры",
    "results_date": "дата подведения итогов",
    "status": "статус закупки",
    "document": "документация",
    "document_indexed": "документ обработан и добавлен в поиск",
    "document_reprocessed": "текст документа повторно извлечён и переиндексирован",
    "document_version": "новая версия документации",
    "lot_added": "позиции закупки",
    "delivery_address": "место поставки",
    "delivery_region": "регион поставки",
    "advance_percent": "аванс",
    "payment_terms": "условия оплаты",
    "bid_security_amount": "обеспечение заявки",
    "contract_security_amount": "обеспечение контракта",
    "bid_security_percent": "процент обеспечения заявки",
    "contract_security_percent": "процент обеспечения контракта",
    "independent_guarantee_required": "независимая гарантия",
    "bid_security_form": "форма обеспечения заявки",
    "contract_security_form": "форма обеспечения контракта",
    "final_price": "цена контракта",
    "participants_count": "количество участников",
    "protocol": "протокол подведения итогов",
}


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


async def run_watched_tender_change_notifications(session: AsyncSession) -> int:
    """Create one account-level notification per watched tender/change batch.

    The latest notification timestamp acts as the cursor, so this needs no
    additional migration or mutable cursor column. Watch rows are locked with
    SKIP LOCKED to prevent duplicate alerts from overlapping Celery runs.
    """
    favorites = (
        await session.execute(select(TenderFavorite).with_for_update(skip_locked=True))
    ).scalars().all()
    saved = (
        await session.execute(
            select(SavedTender)
            .where(SavedTender.is_hidden.is_(False))
            .with_for_update(skip_locked=True)
        )
    ).scalars().all()

    watch_created: dict[tuple[object, object], list[datetime]] = defaultdict(list)
    for row in favorites:
        watch_created[(row.account_id, row.tender_id)].append(row.created_at)
    for row in saved:
        watch_created[(row.account_id, row.tender_id)].append(row.created_at)
    if not watch_created:
        return 0

    account_ids = {pair[0] for pair in watch_created}
    tender_ids = {pair[1] for pair in watch_created}
    previous_notifications = (
        await session.execute(
            select(Notification)
            .where(
                Notification.account_id.in_(account_ids),
                Notification.related_tender_id.in_(tender_ids),
                or_(
                    Notification.title == WATCH_NOTIFICATION_TITLE,
                    Notification.title.like("Изменена закупка по шаблону%"),
                ),
            )
            .order_by(Notification.created_at.desc())
        )
    ).scalars().all()

    last_notified: dict[tuple[object, object], datetime] = {}
    for notification in previous_notifications:
        pair = (notification.account_id, notification.related_tender_id)
        if pair not in last_notified:
            last_notified[pair] = notification.created_at

    since_by_pair: dict[tuple[object, object], datetime] = {}
    for pair, created_values in watch_created.items():
        first_watch = min(_utc(value) for value in created_values)
        cursor = last_notified.get(pair)
        since_by_pair[pair] = max(first_watch, _utc(cursor)) if cursor else first_watch

    earliest_cursor = min(since_by_pair.values())
    changes = (
        await session.execute(
            select(TenderChange)
            .where(
                TenderChange.tender_id.in_(tender_ids),
                TenderChange.detected_at > earliest_cursor,
            )
            .order_by(TenderChange.detected_at.asc())
        )
    ).scalars().all()
    changes_by_tender: dict[object, list[TenderChange]] = defaultdict(list)
    for change in changes:
        changes_by_tender[change.tender_id].append(change)

    if not changes:
        return 0

    members = (
        await session.execute(
            select(AccountMember)
            .where(AccountMember.account_id.in_(account_ids))
            .options(selectinload(AccountMember.user))
        )
    ).scalars().all()
    members_by_account: dict[object, list[AccountMember]] = defaultdict(list)
    for member in members:
        if member.user is not None:
            members_by_account[member.account_id].append(member)

    tenders = (
        await session.execute(select(Tender).where(Tender.id.in_(tender_ids)))
    ).scalars().all()
    tenders_by_id = {tender.id: tender for tender in tenders}

    notifications_created = 0
    for pair, cursor in since_by_pair.items():
        account_id, tender_id = pair
        tender_changes = [
            change for change in changes_by_tender.get(tender_id, [])
            if _utc(change.detected_at) > cursor
        ]
        if not tender_changes:
            continue

        tender = tenders_by_id.get(tender_id)
        account_members = members_by_account.get(account_id, [])
        if tender is None or not account_members:
            continue

        field_names = list(dict.fromkeys(
            _FIELD_LABELS.get(change.field_name, change.field_name or "сведения о закупке")
            for change in tender_changes
        ))
        body = (
            f"{tender.registry_number}: обнаружены изменения — "
            + ", ".join(field_names)
            + ". Откройте карточку закупки, чтобы проверить актуальные сведения."
        )
        for member in account_members:
            session.add(
                Notification(
                    account_id=account_id,
                    user_id=member.user_id,
                    channel=NotificationChannel.INTERNAL,
                    title=WATCH_NOTIFICATION_TITLE,
                    body=body,
                    related_tender_id=tender_id,
                )
            )
            notifications_created += 1

    await session.flush()
    return notifications_created
