"""
Email-дайджест уведомлений (правки пользователя, раздел 3): "по аналогии с
Контур.Экстерн" — одно письмо в сутки (или реже, по настройке
notification_frequency_days) со списком задач по закупкам, требующим
внимания прямо сейчас.

Три типа напоминаний — ПО ТЕКСТУ правок, без додумывания сверх явно сказанного:

3.1. "Подготовка заявки" — пока саркупка в статусе PREPARING_BID, она в
     дайджесте КАЖДЫЙ раз, независимо от того, прошёл ли срок подачи (в тексте
     правок нет условия "пока не прошёл дедлайн" — единственное условие
     остановки явно названо: "После перевода в статус «Подана» такие
     уведомления прекращаются").
3.2. "Предстоящий аукцион" — пока статус SUBMITTED, и ТОЛЬКО пока дата
     проведения процедуры (Tender.procedure_date) ещё не наступила — это
     единственный тип напоминания, где правки явно описывают
     дедлайн-условие остановки: "Уведомления должны прекращаться после
     наступления даты проведения процедуры либо при изменении статуса".
3.3. "Подписание контракта" — пока статус WON И опубликован итоговый
     протокол (TenderProtocol.protocol_type == "final"): контрольный срок
     считается от даты публикации протокола с учётом типа закупки (п.3.3).
     Если протокол ещё не опубликован — честно НЕ напоминаем (дедлайн
     неизвестен, правки прямо говорят "продолжать отслеживать его
     публикацию", не придумывать срок заранее).

Контрольный срок подписания контракта (compute_contract_deadline) — предварительное
правило из самих правок пользователя ("это предварительные правила... при
реализации необходимо учитывать действующие нормы 44-ФЗ/223-ФЗ... а не просто
механическое прибавление календарных дней"): различаем только "запрос
котировок в электронной форме по 44-ФЗ" (+1 день) от всех остальных (+2 дня).
Честная оговорка: ProcedureType.REQUEST_FOR_QUOTATIONS в этом проекте не
различает бумажную/электронную форму (отдельного под-поля на этот случай в
источнике нет) — но по действующей редакции 44-ФЗ запрос котировок сегодня
проводится только в электронной форме, так что это не домысел, а текущая
правовая реальность, а не "любой способ закупки минус исключения".
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.models import (
    Account,
    AccountMember,
    Notification,
    NotificationChannel,
    ProcedureType,
    SavedTender,
    Tender,
    TenderLaw,
    TenderProtocol,
    WorkboardStatus,
)
from app.services.email import EmailServiceUnavailableError, OutgoingEmail, send_email

logger = logging.getLogger("notifications")

# Шаг, с которым Celery-задача реально проверяет аккаунты (см. beat_schedule в
# app/celery_app.py: "check-notification-digests-every-10-minutes"). Если
# интервал задачи поменяют — ОБЯЗАТЕЛЬНО поменять и здесь, иначе окно
# совпадения "время отправки" перестанет попадать в прогон.
CHECK_INTERVAL_MINUTES = 10

MOSCOW_TZ = timezone(timedelta(hours=3))

_KIND_LABELS = {
    "application": "Подать заявку",
    "auction": "Участие в аукционе",
    "contract": "Подписать контракт",
}


@dataclass
class ReminderItem:
    kind: str  # "application" | "auction" | "contract"
    saved_tender_id: object
    tender: Tender
    deadline: datetime | date | None
    deadline_has_time: bool = True
    deadline_note: str | None = None


def _as_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _deadline_is_upcoming(value: datetime | date, has_time: bool, now: datetime) -> bool:
    now_moscow = _as_aware_utc(now).astimezone(MOSCOW_TZ)
    if isinstance(value, datetime):
        aware = _as_aware_utc(value)
        return aware > now if has_time else aware.astimezone(MOSCOW_TZ).date() >= now_moscow.date()
    return value >= now_moscow.date()


def _deadline_sort_key(item: ReminderItem):
    if item.deadline is None:
        return (1, datetime.max.replace(tzinfo=timezone.utc))
    if isinstance(item.deadline, datetime):
        value = _as_aware_utc(item.deadline).astimezone(MOSCOW_TZ)
        if not item.deadline_has_time:
            value = datetime.combine(value.date(), datetime.max.time(), tzinfo=MOSCOW_TZ)
        return (0, value)
    return (0, datetime.combine(item.deadline, datetime.max.time(), tzinfo=MOSCOW_TZ))


def compute_contract_deadline(tender: Tender, protocol: TenderProtocol | None) -> date | None:
    """Return only a deadline supported by source data and the applicable law.

    223-FZ competitive procurement: the ordinary outer limit is 20 calendar
    days from publication of the final protocol (part 15, article 3.2).
    Approval/complaint cases have a separate five-day rule and are not inferred
    without source evidence.

    44-FZ: the supplier's signing period runs from publication of the contract
    draft (normally five working days; for an electronic quotation, one working
    day). The connector currently stores the final protocol but not the draft
    publication timestamp, so deriving a due date from the protocol would be
    misleading. Non-competitive 223-FZ procurements are governed by the
    customer's procurement regulation and are not assigned a generic deadline.
    """
    if protocol is None or protocol.published_at is None:
        return None
    if tender.law != TenderLaw.FZ_223:
        return None

    competitive_types = {
        ProcedureType.ELECTRONIC_AUCTION,
        ProcedureType.OPEN_TENDER,
        ProcedureType.REQUEST_FOR_QUOTATIONS,
        ProcedureType.REQUEST_FOR_PROPOSALS,
    }
    if tender.procedure_type not in competitive_types:
        return None

    published_moscow = _as_aware_utc(protocol.published_at).astimezone(MOSCOW_TZ)
    return published_moscow.date() + timedelta(days=20)

async def collect_reminders_for_account(session: AsyncSession, account_id) -> list[ReminderItem]:
    now = datetime.now(timezone.utc)
    stmt = (
        select(SavedTender)
        .where(SavedTender.account_id == account_id, SavedTender.is_hidden.is_(False))
        .options(selectinload(SavedTender.tender).selectinload(Tender.protocols))
    )
    saved_list = (await session.execute(stmt)).scalars().all()

    items: list[ReminderItem] = []
    for saved in saved_list:
        tender = saved.tender
        if tender is None:
            continue

        if saved.status == WorkboardStatus.PREPARING_BID:
            items.append(
                ReminderItem(
                    kind="application", saved_tender_id=saved.id, tender=tender, deadline=tender.submission_end_date,
                    deadline_has_time=tender.submission_end_date_has_time
                )
            )
        elif saved.status == WorkboardStatus.SUBMITTED:
            deadline = tender.procedure_date
            has_time = tender.procedure_date_has_time
            # Без даты самой процедуры нельзя честно создать напоминание об
            # аукционе: дата подведения итогов (results_date) не заменяет её.
            if deadline is not None and _deadline_is_upcoming(deadline, has_time, now):
                items.append(ReminderItem(kind="auction", saved_tender_id=saved.id, tender=tender, deadline=deadline, deadline_has_time=has_time))
        elif saved.status == WorkboardStatus.WON:
            protocols = tender.protocols or []
            final_protocols = [
                p for p in protocols
                if p.protocol_type == "final" and p.published_at is not None
            ]
            final_protocol = max(final_protocols, key=lambda p: p.published_at) if final_protocols else None
            if final_protocol is not None:
                # Отменённый итоговый протокол не создаёт обязанности
                # подписывать контракт. Синхронизируем это правило с
                # contractSigningInfo() в карточке закупки.
                is_cancelled = any(
                    p.protocol_type == "cancellation"
                    and p.protocol_number
                    and p.protocol_number == final_protocol.protocol_number
                    and (
                        p.published_at is None
                        or p.published_at >= final_protocol.published_at
                    )
                    for p in protocols
                )
                contract_deadline = (
                    None if is_cancelled else compute_contract_deadline(tender, final_protocol)
                )
                if contract_deadline is not None:
                    items.append(
                        ReminderItem(
                            kind="contract",
                            saved_tender_id=saved.id,
                            tender=tender,
                            deadline=contract_deadline,
                            deadline_has_time=False,
                            deadline_note=(
                                "ч. 15 ст. 3.2 223-ФЗ; обычный предельный срок, "
                                "при одобрении или жалобе применяется специальное правило"
                            ),
                        )
                    )

    return items


def _task_count_phrase(count: int) -> str:
    # "1 задачей" / "2 задачами" / "5 задачами" — творительный падеж: только
    # единственное число отличается от множественного ("одной задачей" vs
    # "N задачами" для любого N >= 2), пример из текста правок — "2 задачами".
    return f"{count} задачей" if count == 1 else f"{count} задачами"


def build_digest(items: list[ReminderItem]) -> tuple[str, str]:
    """Возвращает (тема письма, текст письма) — пример структуры из правок п.3."""
    settings = get_settings()
    subject = f"TenderOS: напоминаем, что пора заняться {_task_count_phrase(len(items))}"

    lines = [f"Напоминаем, что пора заняться {_task_count_phrase(len(items))}.", ""]
    for item in sorted(items, key=_deadline_sort_key):
        label = _KIND_LABELS[item.kind]
        if item.deadline is None:
            deadline_text = "срок пока не определён"
        elif isinstance(item.deadline, datetime) and item.deadline_has_time:
            deadline_text = f"срок — {_as_aware_utc(item.deadline).astimezone(MOSCOW_TZ):%d.%m.%Y %H:%M} (МСК)"
        elif isinstance(item.deadline, datetime):
            deadline_text = f"срок — {_as_aware_utc(item.deadline).astimezone(MOSCOW_TZ):%d.%m.%Y}"
        else:
            deadline_text = f"срок — {item.deadline:%d.%m.%Y}"
        if item.deadline_note:
            deadline_text += f" ({item.deadline_note})"
        link = f"{settings.frontend_base_url}/?tender={item.tender.id}"
        lines.append(f"• [{label}] {item.tender.title or item.tender.subject} — {deadline_text}\n  {link}")

    return subject, "\n".join(lines)


def _notification_time_bucket(hh_mm: str) -> tuple[int, int] | None:
    try:
        hh, mm = hh_mm.split(":")
        return int(hh), int(mm) // CHECK_INTERVAL_MINUTES
    except (ValueError, AttributeError):
        return None


def should_send_digest_now(account: Account, now: datetime) -> bool:
    if not account.notifications_enabled:
        return False

    bucket = _notification_time_bucket(account.notification_time)
    if bucket is None:
        return False
    now_moscow = _as_aware_utc(now).astimezone(MOSCOW_TZ)
    if (now_moscow.hour, now_moscow.minute // CHECK_INTERVAL_MINUTES) != bucket:
        return False

    if account.last_digest_sent_at is not None:
        last_sent = _as_aware_utc(account.last_digest_sent_at)
        # Сравниваем календарные даты в одном часовом поясе. Использование
        # now.date() (UTC) ошибочно блокировало ежедневную отправку в первые
        # три часа МСК, когда локальная дата уже сменилась, а UTC — ещё нет.
        days_since = (now_moscow.date() - last_sent.astimezone(MOSCOW_TZ).date()).days
        if days_since < account.notification_frequency_days:
            return False

    return True


async def send_digest_for_account(session: AsyncSession, account: Account, now: datetime) -> int:
    """Возвращает количество реально разосланных писем/уведомлений-замен (0 — если нечего слать)."""
    items = await collect_reminders_for_account(session, account.id)
    if not items:
        # Нечего напоминать — не считаем это "отправкой" (п.9: не плодим
        # пустые уведомления) и не сдвигаем last_digest_sent_at, чтобы как
        # только появится первая реальная задача, письмо ушло без ожидания
        # следующего полного цикла periodичности.
        return 0

    subject, body = build_digest(items)

    members = (
        (
            await session.execute(
                select(AccountMember)
                .where(AccountMember.account_id == account.id)
                .options(selectinload(AccountMember.user))
            )
        )
        .scalars()
        .all()
    )

    sent = 0
    for member in members:
        user = member.user
        if user is None or not user.email:
            continue

        try:
            send_email(OutgoingEmail(to_email=user.email, subject=subject, body_text=body))
            channel = NotificationChannel.EMAIL
        except EmailServiceUnavailableError as exc:
            # Та же честная дисциплина, что и в search_monitoring.py: раз
            # реально отправить нельзя (SMTP не настроен/недоступен), не
            # делаем вид, что письмо ушло — создаём внутреннее уведомление,
            # чтобы задача всё равно была видна пользователю в приложении.
            logger.warning("[%s] email-дайджест не отправлен (%s) — fallback на internal", user.email, exc)
            channel = NotificationChannel.INTERNAL

        session.add(
            Notification(
                account_id=account.id,
                user_id=user.id,
                channel=channel,
                title=subject,
                body=body,
                related_tender_id=items[0].tender.id if len(items) == 1 else None,
            )
        )
        sent += 1

    account.last_digest_sent_at = now
    await session.flush()
    return sent


async def run_notification_digests(session: AsyncSession) -> int:
    now = datetime.now(timezone.utc)
    # Блокировка строки аккаунта сериализует параллельные прогоны Celery:
    # второй воркер пропустит уже обрабатываемый аккаунт и не отправит
    # повторный дайджест в том же временном окне.
    accounts = (
        (
            await session.execute(
                select(Account)
                .where(Account.notifications_enabled.is_(True))
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    total_sent = 0
    for account in accounts:
        if not should_send_digest_now(account, now):
            continue
        total_sent += await send_digest_for_account(session, account, now)
    await session.commit()
    return total_sent
