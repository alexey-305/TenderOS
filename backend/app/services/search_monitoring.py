"""
Мониторинг сохранённых поисковых шаблонов (раздел 10 ТЗ).

Правило уведомлений: на ПЕРВОМ прогоне шаблона (last_run_at is None)
уведомления не создаются — иначе при создании шаблона по уже существующей
истории закупок пользователь получил бы шквал уведомлений про тендеры,
которые для него вовсе не новые. Уведомляем только о закупках, появившихся
(created_at) строго после last_run_at — то есть о реально новых с момента
предыдущего прогона.

Внутренние уведомления создаются в приложении. Email-дайджест отправляется
отдельным сервисом только при настроенной SMTP-конфигурации; Telegram пока
не подключён.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import Select, Text, and_, cast, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AccountMember,
    ChangeKind,
    Notification,
    NotificationChannel,
    Organization,
    ProcedureType,
    SearchTemplate,
    TenderLot,
    Tender,
    TenderChange,
    TenderDocument,
    TenderLaw,
    TenderStatus,
)

# Максимум уведомлений за один прогон одного шаблона — предохранитель от
# шквала личных уведомлений, если за период накопилось очень много совпадений
# (например, после долгого простоя мониторинга). Сам SearchTemplate.last_found_count
# при этом отражает честное полное количество совпадений, а не урезанное.
from app.services.search_index import IndexUnavailableError, search_template_ids
from app.services.watch_notifications import WATCH_NOTIFICATION_TITLE

MAX_NOTIFICATIONS_PER_RUN = 50

# Та же "закрытая" семантика, что и в app/routers/tenders.py (active_only) —
# продублировано здесь намеренно, а не импортировано из роутера, чтобы не
# тянуть зависимость сервиса на HTTP-слой.
_CLOSED_STATUSES = (TenderStatus.COMPLETED, TenderStatus.CANCELLED, TenderStatus.FAILED, TenderStatus.UNKNOWN)


@dataclass
class MonitoringRunResult:
    template_id: object
    total_matches: int
    new_matches: int
    changed_matches: int
    notifications_created: int


def apply_search_template_filters(stmt: Select, filters: dict) -> Select:
    """
    Применяет filters (тот же набор ключей, что принимает GET /api/tenders:
    q, law, status, region, min_nmck, max_nmck, okpd2, procedure_type,
    customer, active_only, is_favorite) к запросу Tender.

    Специально работает напрямую по Postgres (ILIKE для q/okpd2), а не через
    OpenSearch — мониторинг фоновый, периодический, и не обязан зависеть
    от доступности поискового кластера; совпадение с основным API по
    смыслу фильтров важнее, чем совпадение по технологии поиска текста.

    Реальный найденный баг (2026-12-03): форма "Сохранённые ключи"
    (frontend/src/pages/SearchTemplatesPage.jsx) все это время сохраняла
    ключевую фразу под filters["phrase"], а не filters["q"] — эта функция
    читала только "q". Из-за этого ключевая фраза НИ РАЗУ фактически не
    применялась как фильтр ни в фоновом мониторинге, ни в "прогнать ключ"
    (GET /api/search-templates/{id}/tenders) — обе ветки молча откатывались
    на фильтрацию только по закону/региону (или вообще без фильтра). Форма
    теперь сохраняет под "q" (приведено к единому именованию с GET
    /api/tenders), но здесь на всякий случай читаем оба ключа — чтобы уже
    существующие в базе пользователя шаблоны (сохранённые через старую
    версию формы) заработали сразу же, без необходимости пересоздавать
    каждый ключ руками.
    """
    # Прямые вызовы этой функции сохраняют legacy SQL-поведение q/phrase.
    # find_template_tenders удаляет эти ключи перед вызовом, поскольку
    # полнотекстовый поиск должен находить совпадения и только в документах.
    q = filters.get("q") or filters.get("phrase")
    if q:
        stmt = stmt.where(or_(
            Tender.title.ilike("%" + str(q) + "%"),
            Tender.subject.ilike("%" + str(q) + "%"),
            Tender.description.ilike("%" + str(q) + "%"),
        ))

    laws = filters.get("laws") or ([filters["law"]] if filters.get("law") else [])
    if isinstance(laws, str):
        laws = [laws]
    if laws:
        stmt = stmt.where(Tender.law.in_([TenderLaw(x) for x in laws]))

    status = filters.get("status")
    if status:
        stmt = stmt.where(Tender.status == TenderStatus(status))

    regions = filters.get("regions") or ([filters["region"]] if filters.get("region") else [])
    if isinstance(regions, str):
        regions = [regions]
    if regions:
        stmt = stmt.where(or_(*[Tender.region.ilike(f"%{value}%") for value in regions]))

    delivery_regions = filters.get("delivery_regions") or []
    if isinstance(delivery_regions, str):
        delivery_regions = [delivery_regions]
    if delivery_regions:
        stmt = stmt.where(or_(*[Tender.delivery_region.ilike(f"%{value}%") for value in delivery_regions]))

    procurement_categories = filters.get("procurement_categories") or []
    if isinstance(procurement_categories, str):
        procurement_categories = [procurement_categories]
    allowed_categories = {"goods", "work", "service"}
    procurement_categories = [value for value in procurement_categories if value in allowed_categories]
    if procurement_categories:
        lot_category_match = select(TenderLot.tender_id).where(
            TenderLot.procurement_category.in_(procurement_categories)
        )
        stmt = stmt.where(or_(
            Tender.procurement_category.in_(procurement_categories),
            Tender.id.in_(lot_category_match),
        ))

    procurement_directions = filters.get("procurement_directions") or []
    if isinstance(procurement_directions, str):
        procurement_directions = [procurement_directions]
    allowed_directions = {"equipment", "materials", "construction", "services"}
    procurement_directions = [value for value in procurement_directions if value in allowed_directions]
    if procurement_directions:
        stmt = stmt.where(Tender.procurement_direction.in_(procurement_directions))

    customer_inns = filters.get("customer_inns") or []
    if isinstance(customer_inns, str):
        customer_inns = [customer_inns]
    customer_inns = [str(value).strip() for value in customer_inns if str(value).strip()]
    if customer_inns:
        customer_ids = select(Organization.id).where(Organization.inn.in_(customer_inns))
        stmt = stmt.where(Tender.customer_id.in_(customer_ids))

    min_nmck = filters.get("min_nmck")
    if min_nmck is not None:
        stmt = stmt.where(Tender.nmck >= min_nmck)

    max_nmck = filters.get("max_nmck")
    if max_nmck is not None:
        stmt = stmt.where(Tender.nmck <= max_nmck)

    # ОКПД2 — классический критерий "ключа" на рынке (аналогично Тендерплан/
    # Сельдон): код задаётся префиксом группы (например "26" или "26.20"), а
    # не точным совпадением, поэтому ILIKE "26%", а не точное равенство.
    okpd2_codes = filters.get("okpd2_codes") or []
    if isinstance(okpd2_codes, str):
        okpd2_codes = [okpd2_codes]
    okpd2_codes = [str(value).strip() for value in okpd2_codes if str(value).strip()]
    okpd2 = filters.get("okpd2")
    if okpd2 and not okpd2_codes:
        okpd2_codes = [str(okpd2).strip()]
    if okpd2_codes:
        code_conditions = [Tender.okpd2.ilike(f"{code}%") for code in okpd2_codes]
        # 223-ФЗ: один TenderLot может содержать несколько lotItems.
        # Ищем префикс ОКПД2 во вложенном JSON, иначе профиль видел бы только
        # первую позицию лота и пропускал закупки с нужным кодом в следующих.
        lot_items_text = cast(TenderLot.items, Text)
        lot_item_conditions = [
            lot_items_text.ilike(f'%"okpd2"%"{code}%')
            for code in okpd2_codes
        ]
        lot_match = select(TenderLot.tender_id).where(
            or_(
                *[TenderLot.okpd2.ilike(f"{code}%") for code in okpd2_codes],
                *lot_item_conditions,
            )
        )
        stmt = stmt.where(or_(*code_conditions, Tender.id.in_(lot_match)))

    procedure_types = filters.get("procedure_types") or ([filters["procedure_type"]] if filters.get("procedure_type") else [])
    if isinstance(procedure_types, str):
        procedure_types = [procedure_types]
    if procedure_types:
        stmt = stmt.where(Tender.procedure_type.in_([ProcedureType(x) for x in procedure_types]))

    statuses = filters.get("statuses") or ([filters["status"]] if filters.get("status") else [])
    if isinstance(statuses, str):
        statuses = [statuses]
    if statuses:
        stmt = stmt.where(Tender.status.in_([TenderStatus(x) for x in statuses]))

    deadline_days = filters.get("submission_deadline_days")
    if deadline_days is not None:
        # Presets are calendar days in Moscow time, not rolling 24-hour windows.
        moscow_tz = timezone(timedelta(hours=3))
        today_start = datetime.now(moscow_tz).replace(hour=0, minute=0, second=0, microsecond=0)
        end_exclusive = today_start + timedelta(days=int(deadline_days) + 1)
        stmt = stmt.where(
            Tender.submission_end_date.is_not(None),
            Tender.submission_end_date >= today_start.astimezone(timezone.utc),
            Tender.submission_end_date < end_exclusive.astimezone(timezone.utc),
        )

    deadline_from = filters.get("submission_deadline_from")
    deadline_to = filters.get("submission_deadline_to")
    moscow_tz = timezone(timedelta(hours=3))

    def _deadline_bound(value: object, *, upper: bool = False) -> tuple[datetime, bool]:
        raw = str(value)
        parsed = datetime.fromisoformat(raw)
        date_only = len(raw) == 10
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=moscow_tz)
        if upper and date_only:
            return parsed + timedelta(days=1), True
        return parsed, False

    if deadline_from:
        bound, _ = _deadline_bound(deadline_from)
        stmt = stmt.where(Tender.submission_end_date >= bound)
    if deadline_to:
        bound, exclusive = _deadline_bound(deadline_to, upper=True)
        stmt = stmt.where(
            Tender.submission_end_date < bound if exclusive else Tender.submission_end_date <= bound
        )

    customer = filters.get("customer")
    if customer:
        stripped = str(customer).strip()
        if stripped.isdigit() and len(stripped) in (10, 12):
            customer_match = select(Organization.id).where(Organization.inn == stripped)
        else:
            customer_match = select(Organization.id).where(Organization.name.ilike(f"%{customer}%"))
        stmt = stmt.where(Tender.customer_id.in_(customer_match))

    sme_only = filters.get("sme_only")
    if sme_only is not None:
        stmt = stmt.where(Tender.sme_only.is_(bool(sme_only)))
    sme_modes = filters.get("sme_participation_modes") or []
    if isinstance(sme_modes, str):
        sme_modes = [sme_modes]
    allowed_sme_modes = {"exclusive", "required_involvement", "unrestricted"}
    sme_modes = [value for value in sme_modes if value in allowed_sme_modes]
    if sme_modes:
        stmt = stmt.where(Tender.sme_participation_mode.in_(sme_modes))

    for filter_name, column in (
        ("bid_security", Tender.bid_security_required),
        ("contract_security", Tender.contract_security_required),
        ("independent_guarantee", Tender.independent_guarantee_required),
    ):
        mode = filters.get(filter_name, "any")
        if mode == "has":
            stmt = stmt.where(column.is_(True))
        elif mode == "none":
            # NULL means source data is absent/unknown, not "no security".
            stmt = stmt.where(column.is_(False))

    advance_percent_min = filters.get("advance_percent_min")
    if advance_percent_min is not None:
        stmt = stmt.where(Tender.advance_percent.is_not(None), Tender.advance_percent >= advance_percent_min)

    bid_security_percent_min = filters.get("bid_security_percent_min")
    if bid_security_percent_min is not None:
        stmt = stmt.where(Tender.bid_security_percent.is_not(None), Tender.bid_security_percent >= bid_security_percent_min)
    contract_security_percent_min = filters.get("contract_security_percent_min")
    if contract_security_percent_min is not None:
        stmt = stmt.where(Tender.contract_security_percent.is_not(None), Tender.contract_security_percent >= contract_security_percent_min)

    payment_terms_contains = filters.get("payment_terms_contains")
    if payment_terms_contains:
        stmt = stmt.where(Tender.payment_terms.ilike(f"%{payment_terms_contains}%"))
    payment_days_type = filters.get("payment_days_type")
    if payment_days_type in {"working", "calendar"}:
        stmt = stmt.where(Tender.payment_days_type == payment_days_type)

    payment_days_min = filters.get("payment_after_delivery_days_min")
    payment_days_max = filters.get("payment_after_delivery_days_max")
    if payment_days_min is not None:
        stmt = stmt.where(
            Tender.payment_after_delivery_days.is_not(None),
            Tender.payment_after_delivery_days >= int(payment_days_min),
        )
    if payment_days_max is not None:
        stmt = stmt.where(
            Tender.payment_after_delivery_days.is_not(None),
            Tender.payment_after_delivery_days <= int(payment_days_max),
        )
    for filter_name, column in (
        ("experience_required", Tender.experience_required),
        ("license_required", Tender.license_required),
        ("additional_participant_requirements", Tender.additional_participant_requirements),
    ):
        required = filters.get(filter_name)
        if required is True:
            # NULL (unknown) is never treated as a confirmed positive.
            stmt = stmt.where(column.is_(True))
        elif required is False:
            # Explicitly filter only documents that confirm absence.
            # NULL (unknown) is not equivalent to False.
            stmt = stmt.where(column.is_(False))

    participant_requirements_contains = filters.get("participant_requirements_contains")
    if participant_requirements_contains:
        stmt = stmt.where(Tender.participant_requirements.ilike(f"%{participant_requirements_contains}%"))
    advantages_contains = filters.get("advantages_contains")
    if advantages_contains:
        stmt = stmt.where(Tender.advantages.ilike(f"%{advantages_contains}%"))
    delivery_address_contains = filters.get("delivery_address_contains")
    if delivery_address_contains:
        stmt = stmt.where(Tender.delivery_address.ilike(f"%{delivery_address_contains}%"))
    security_form_contains = filters.get("security_form_contains")
    if security_form_contains:
        stmt = stmt.where(or_(
            Tender.bid_security_form.ilike(f"%{security_form_contains}%"),
            Tender.contract_security_form.ilike(f"%{security_form_contains}%"),
        ))

    national_regimes = filters.get("national_regime") or []
    if isinstance(national_regimes, str):
        national_regimes = [national_regimes]
    if national_regimes:
        stmt = stmt.where(
            Tender.national_regime_known.is_(True),
            or_(*[
                cast(Tender.national_regime, Text).ilike(f'%"{value}"%')
                for value in national_regimes
            ]),
        )
    if filters.get("national_regime_none"):
        stmt = stmt.where(
            Tender.national_regime_known.is_(True),
            cast(Tender.national_regime, Text) == "[]",
        )

    if filters.get("active_only"):
        now = datetime.now(timezone.utc)
        stmt = stmt.where(
            Tender.status.not_in(_CLOSED_STATUSES)
            & (Tender.submission_end_date.is_(None) | (Tender.submission_end_date >= now))
        )

    return stmt




async def find_template_tenders(session: AsyncSession, filters: dict) -> list[Tender]:
    """Единый исполнитель поискового профиля для выдачи и фонового мониторинга."""
    structured_filters = dict(filters or {})
    for text_key in ("q", "phrase", "include_terms", "keywords", "exclude_terms", "excluded_terms", "match_mode"):
        structured_filters.pop(text_key, None)
    stmt = apply_search_template_filters(select(Tender), structured_filters)
    terms = filters.get("include_terms") or filters.get("keywords") or []
    if isinstance(terms, str):
        terms = [terms]
    q = filters.get("q") or filters.get("phrase")
    if q:
        terms = [q, *terms]
    terms = [str(x).strip() for x in terms if str(x).strip()]
    excluded = filters.get("exclude_terms") or filters.get("excluded_terms") or []
    if isinstance(excluded, str):
        excluded = [excluded]

    def document_contains(term: str):
        return exists(
            select(TenderDocument.id).where(
                TenderDocument.tender_id == Tender.id,
                TenderDocument.is_indexed.is_(True),
                TenderDocument.is_current.is_(True),
                func.coalesce(TenderDocument.extracted_text, "").ilike("%" + term + "%"),
            )
        )

    use_postgres_text_fallback = bool(terms)
    if terms:
        try:
            ids = await search_template_ids(filters or {})
            if ids:
                stmt = stmt.where(Tender.id.in_([uuid.UUID(value) for value in ids]))
                use_postgres_text_fallback = False
            # Empty index result is not proof of no match: document processing
            # and index refresh are asynchronous. Search Postgres in that case.
        except IndexUnavailableError:
            # Fallback по тексту карточки и актуальным версиям вложений в PostgreSQL.
            pass

    if use_postgres_text_fallback:
        term_clauses = [
            or_(
                Tender.title.ilike("%" + term + "%"),
                Tender.subject.ilike("%" + term + "%"),
                func.coalesce(Tender.description, "").ilike("%" + term + "%"),
                func.coalesce(Tender.participant_requirements, "").ilike("%" + term + "%"),
                func.coalesce(Tender.advantages, "").ilike("%" + term + "%"),
                func.coalesce(Tender.delivery_address, "").ilike("%" + term + "%"),
                func.coalesce(Tender.payment_terms, "").ilike("%" + term + "%"),
                func.coalesce(Tender.bid_security_form, "").ilike("%" + term + "%"),
                func.coalesce(Tender.contract_security_form, "").ilike("%" + term + "%"),
                document_contains(term),
            )
            for term in terms
        ]
        if term_clauses:
            if filters.get("match_mode", "any") == "any":
                stmt = stmt.where(or_(*term_clauses))
            else:
                stmt = stmt.where(and_(*term_clauses))
    for term in excluded:
        stmt = stmt.where(~or_(
            Tender.title.ilike("%" + str(term) + "%"),
            Tender.subject.ilike("%" + str(term) + "%"),
            func.coalesce(Tender.description, "").ilike("%" + str(term) + "%"),
            func.coalesce(Tender.participant_requirements, "").ilike("%" + str(term) + "%"),
            func.coalesce(Tender.advantages, "").ilike("%" + str(term) + "%"),
            func.coalesce(Tender.delivery_address, "").ilike("%" + str(term) + "%"),
            func.coalesce(Tender.payment_terms, "").ilike("%" + str(term) + "%"),
            func.coalesce(Tender.bid_security_form, "").ilike("%" + str(term) + "%"),
            func.coalesce(Tender.contract_security_form, "").ilike("%" + str(term) + "%"),
            document_contains(str(term)),
        ))

    return list((await session.execute(stmt)).scalars().unique().all())


async def run_template_monitoring(session: AsyncSession, template: SearchTemplate) -> MonitoringRunResult:
    run_at = datetime.now(timezone.utc)

    matched_tenders = await find_template_tenders(session, template.filters or {})
    total_matches = len(matched_tenders)

    new_matches: list[Tender] = []
    changed_matches: dict[uuid.UUID, list[TenderChange]] = {}
    notifications_created = 0
    if template.last_run_at is not None:
        new_matches = [tender for tender in matched_tenders if tender.created_at > template.last_run_at]
        new_ids = {tender.id for tender in new_matches}
        matched_ids = [tender.id for tender in matched_tenders if tender.id not in new_ids]
        if matched_ids:
            change_rows = (
                await session.execute(
                    select(TenderChange)
                    .where(
                        TenderChange.tender_id.in_(matched_ids),
                        TenderChange.detected_at > template.last_run_at,
                        TenderChange.kind != ChangeKind.CREATED,
                    )
                    .order_by(TenderChange.detected_at.asc())
                )
            ).scalars().all()
            for change in change_rows:
                changed_matches.setdefault(change.tender_id, []).append(change)

        if new_matches or changed_matches:
            members = (
                (
                    await session.execute(
                        select(AccountMember).where(AccountMember.account_id == template.account_id)
                    )
                )
                .scalars()
                .all()
            )
            for tender in new_matches[:MAX_NOTIFICATIONS_PER_RUN]:
                for member in members:
                    session.add(
                        Notification(
                            account_id=template.account_id,
                            user_id=member.user_id,
                            channel=NotificationChannel.INTERNAL,
                            title=f'Новая закупка по шаблону «{template.name}»',
                            body=tender.title,
                            related_tender_id=tender.id,
                        )
                    )
                    notifications_created += 1

            matched_by_id = {tender.id: tender for tender in matched_tenders}
            already_notified: dict[uuid.UUID, datetime] = {}
            if changed_matches:
                recent_alerts = (
                    await session.execute(
                        select(Notification).where(
                            Notification.account_id == template.account_id,
                            Notification.related_tender_id.in_(changed_matches),
                            or_(
                                Notification.title == WATCH_NOTIFICATION_TITLE,
                                Notification.title.like("Изменена закупка по шаблону%"),
                            ),
                        )
                    )
                ).scalars().all()
                for alert in recent_alerts:
                    if alert.related_tender_id is None:
                        continue
                    previous = already_notified.get(alert.related_tender_id)
                    if previous is None or alert.created_at > previous:
                        already_notified[alert.related_tender_id] = alert.created_at

            for tender_id, changes in list(changed_matches.items())[:MAX_NOTIFICATIONS_PER_RUN]:
                latest_change_at = max(change.detected_at for change in changes)
                alert_at = already_notified.get(tender_id)
                if alert_at is not None and alert_at >= latest_change_at:
                    continue
                tender = matched_by_id.get(tender_id)
                if tender is None:
                    continue
                field_labels = {
                    "nmck": "НМЦК",
                    "submission_end_date": "срок подачи заявок",
                    "status": "статус",
                    "procedure_date": "дата процедуры",
                    "results_date": "дата подведения итогов",
                    "contract_security_amount": "обеспечение контракта",
                    "bid_security_amount": "обеспечение заявки",
                    "independent_guarantee_required": "независимая гарантия",
                    "bid_security_form": "форма обеспечения заявки",
                    "contract_security_form": "форма обеспечения контракта",
                    "payment_terms": "условия оплаты",
                    "advance_percent": "аванс",
                    "bid_security_percent": "процент обеспечения заявки",
                    "contract_security_percent": "процент обеспечения контракта",
                    "delivery_address": "место поставки",
                    "delivery_region": "регион поставки",
                    "document": "документация",
                    "document_indexed": "документ обработан и добавлен в полнотекстовый поиск",
                    "document_reprocessed": "текст документа повторно извлечён и переиндексирован",
                    "document_version": "новая версия документации",
                    "lot_added": "позиции закупки",
                    "final_price": "цена контракта",
                    "participants_count": "количество участников",
                    "protocol": "протокол подведения итогов",
                }
                changed_fields = list(dict.fromkeys(
                    field_labels.get(change.field_name, change.field_name)
                    for change in changes if change.field_name
                ))
                body = "Обновлены сведения: " + ", ".join(changed_fields) if changed_fields else "Обновились сведения о закупке"
                for member in members:
                    session.add(
                        Notification(
                            account_id=template.account_id,
                            user_id=member.user_id,
                            channel=NotificationChannel.INTERNAL,
                            title=f'Изменена закупка по шаблону «{template.name}»',
                            body=f"{tender.title or tender.subject}. {body}",
                            related_tender_id=tender.id,
                        )
                    )
                    notifications_created += 1

    template.last_run_at = run_at
    template.last_found_count = total_matches

    return MonitoringRunResult(
        template_id=template.id,
        total_matches=total_matches,
        new_matches=len(new_matches),
        changed_matches=len(changed_matches),
        notifications_created=notifications_created,
    )


async def run_all_active_templates(session: AsyncSession) -> list[MonitoringRunResult]:
    templates = (
        (await session.execute(select(SearchTemplate).where(SearchTemplate.is_monitoring_active.is_(True))))
        .scalars()
        .all()
    )
    results = [await run_template_monitoring(session, t) for t in templates]
    await session.commit()
    return results
