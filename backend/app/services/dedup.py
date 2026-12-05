"""
Дедупликация закупок из разных источников (п.5 ТЗ).

Правило сопоставления (по приоритету):
1. Уже есть TenderOrigin с тем же (source_id, external_id) — это повторный
   забор той же самой записи того же источника, просто обновляем снэпшот.
2. Есть Tender с тем же registry_number (номер извещения — одна и та же
   закупка, полученная из другого источника) — присоединяем как ещё один
   TenderOrigin к существующей закупке.
3. Иначе — новая закупка: создаём Tender и первый TenderOrigin (is_primary=True).

При каждом изменении значимых полей:
- пишем снэпшот всего состояния в TenderVersion (история не перезаписывается, п.4);
- пишем точечные записи в TenderChange по каждому изменившемуся полю,
  с привязкой к source_id, из которого пришло новое значение.

Это не финальная версия "win rules" (п.5 "правила выбора основного значения
при конфликте") — сейчас новое значение от ЛЮБОГО источника просто
перезаписывает поле Tender с фиксацией в TenderChange. Когда источников
станет больше одного одновременно активного, нужно явно решить, какой
источник приоритетнее по каждому полю (например, ЕИС приоритетнее площадки
для НМЦК) — это отдельная, сознательно отложенная задача.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.base import RawTenderCard
from app.models import (
    AccountMember,
    ChangeKind,
    ElectronicPlatform,
    Notification,
    NotificationChannel,
    Organization,
    OrganizationRole,
    ParticipantResult,
    Tender,
    TenderParticipant,
    TenderChange,
    TenderDocument,
    TenderLot,
    TenderOrigin,
    TenderProtocol,
    UnmatchedProtocol,
    TenderSource,
    TenderVersion,
    TenderFavorite,
)

_WATCH_FIELD_LABELS = {
    "title": "название закупки",
    "subject": "предмет закупки",
    "procurement_category": "категория предмета закупки",
    "procurement_direction": "направление закупки",
    "sme_participation_mode": "условия участия субъектов МСП",
    "national_regime": "национальный режим",
    "national_regime_known": "определённость сведений о национальном режиме",
    "national_regime_basis": "нормативное основание национального режима",
    "nmck": "НМЦК",
    "region": "регион заказчика",
    "delivery_region": "регион поставки",
    "delivery_address": "место поставки",
    "submission_end_date": "срок подачи заявок",
    "procedure_date": "дата процедуры",
    "results_date": "дата подведения итогов",
    "status": "статус закупки",
    "final_price": "цена контракта",
    "participants_count": "количество участников",
    "winner_organization": "победитель закупки",
    "participant_requirements": "требования к участникам",
    "advantages": "преимущества",
    "payment_terms": "условия оплаты",
    "payment_after_delivery_days": "срок оплаты после поставки",
    "advance_percent": "аванс",
    "bid_security_amount": "обеспечение заявки",
    "contract_security_amount": "обеспечение контракта",
    "bid_security_required": "наличие обеспечения заявки",
    "contract_security_required": "наличие обеспечения контракта",
    "independent_guarantee_required": "независимая гарантия",
    "bid_security_form": "форма обеспечения заявки",
    "contract_security_form": "форма обеспечения контракта",
    "bid_security_percent": "процент обеспечения заявки",
    "contract_security_percent": "процент обеспечения контракта",
    "document": "документация",
    "lot_added": "позиции закупки",
    "protocol": "итоговый протокол",
}


async def _notify_favorite_watchers(
    session: AsyncSession, *, tender_id: uuid.UUID, changed_items: list[str]
) -> int:
    """Создаёт account-scoped уведомления для всех участников, наблюдающих за закупкой."""
    labels = list(dict.fromkeys(item for item in changed_items if item))
    if not labels:
        return 0
    account_ids = set(
        (
            await session.execute(
                select(TenderFavorite.account_id).where(TenderFavorite.tender_id == tender_id)
            )
        ).scalars().all()
    )
    if not account_ids:
        return 0
    members = (
        await session.execute(select(AccountMember).where(AccountMember.account_id.in_(account_ids)))
    ).scalars().all()
    if not members:
        return 0
    body = "Изменились сведения: " + ", ".join(labels) + "."
    for member in members:
        session.add(
            Notification(
                account_id=member.account_id,
                user_id=member.user_id,
                channel=NotificationChannel.INTERNAL,
                title="Обновление закупки в наблюдении",
                body=body,
                related_tender_id=tender_id,
            )
        )
    return len(members)


TRACKED_FIELDS = (
    "title", "subject", "procurement_category", "procurement_direction",
    "sme_participation_mode", "national_regime", "national_regime_known", "national_regime_basis", "nmck", "region", "submission_end_date", "status",
    "procedure_type", "procedure_date", "results_date", "okpd2",
    "delivery_address", "delivery_region", "participant_requirements", "advantages",
    "bid_security_amount", "contract_security_amount", "bid_security_required",
    "contract_security_required", "independent_guarantee_required",
    "bid_security_form", "contract_security_form",
    "bid_security_percent", "contract_security_percent",
    "submission_end_date_has_time", "procedure_date_has_time", "results_date_has_time",
    "advance_percent", "sme_only", "national_regime", "national_regime_known",
    "national_regime_basis", "payment_terms",
    "payment_after_delivery_days", "source_url",
)


@dataclass
class UpsertResult:
    tender: Tender
    created: bool
    changed_fields: list[str]


async def _get_source(session: AsyncSession, source_code: str) -> TenderSource:
    result = await session.execute(select(TenderSource).where(TenderSource.code == source_code))
    source = result.scalar_one_or_none()
    if source is None:
        raise ValueError(f"Источник '{source_code}' отсутствует в реестре TenderSource")
    return source


async def get_or_create_organization(
    session: AsyncSession, *, inn: str, name: str, role: OrganizationRole = OrganizationRole.CUSTOMER
) -> Organization:
    result = await session.execute(select(Organization).where(Organization.inn == inn))
    org = result.scalar_one_or_none()
    if org is not None:
        if org.role != role and org.role != OrganizationRole.BOTH:
            org.role = OrganizationRole.BOTH
        return org

    org = Organization(inn=inn, name=name, role=role)
    session.add(org)
    await session.flush()
    return org


async def get_or_create_platform(
    session: AsyncSession, *, name: str, url: str | None = None
) -> ElectronicPlatform:
    """
    Электронная площадка — commonInfo/ETP (имя/код/домашняя страница),
    подтверждено реальным извещением, 2026-11-27. Ключ сопоставления — имя
    площадки (ElectronicPlatform.name уникально): так же, как и Organization,
    модель уже существовала (видимо, задумывалась заранее), но ничего в неё
    никогда не писалось — connector.extract_tender_defaults() не имеет
    доступа к сессии БД, поэтому ресолвинг по имени делается здесь, так же,
    как get_or_create_organization().
    """
    result = await session.execute(select(ElectronicPlatform).where(ElectronicPlatform.name == name))
    platform = result.scalar_one_or_none()
    if platform is not None:
        if url and not platform.url:
            platform.url = url
        return platform

    platform = ElectronicPlatform(name=name, url=url)
    session.add(platform)
    await session.flush()
    return platform


def _snapshot(tender: Tender) -> dict:
    return {
        field: (str(getattr(tender, field)) if getattr(tender, field) is not None else None)
        for field in TRACKED_FIELDS
    }


async def upsert_tender_from_card(
    session: AsyncSession, *, source_code: str, card: RawTenderCard, defaults: dict
) -> UpsertResult:
    """
    defaults — обязательные поля Tender (title, subject, law), которые
    коннектор должен извлечь из card.data перед вызовом; сервис
    дедупликации не знает формата конкретного источника.

    Если карточка несёт card.customer (ИНН заказчика — впервые реально
    появилось у коннектора ЕИС), организация находится/создаётся здесь
    (get_or_create_organization), а её id подмешивается в defaults как
    customer_id — connector.extract_tender_defaults() не имеет доступа
    к сессии БД и сам этого сделать не может.
    """
    source = await _get_source(session, source_code)

    # platform_code/platform_name/platform_url — технические ключи,
    # добавленные connector.extract_tender_defaults() (сейчас только
    # EisConnector, см. app/connectors/eis.py), НЕ являются полями модели
    # Tender напрямую — это сырые данные для ресолвинга ElectronicPlatform
    # (см. get_or_create_platform выше), поэтому убираем их из defaults ДО
    # setattr-цикла и подмешиваем взамен уже разрешённый platform_id — точно
    # так же, как уже делалось для customer_id/Organization ниже.
    defaults = dict(defaults)
    platform_name = defaults.pop("platform_name", None)
    platform_url = defaults.pop("platform_url", None)
    defaults.pop("platform_code", None)
    if platform_name:
        platform = await get_or_create_platform(session, name=platform_name, url=platform_url)
        defaults["platform_id"] = platform.id

    if card.customer and card.customer.get("inn"):
        organization = await get_or_create_organization(
            session,
            inn=card.customer["inn"],
            name=card.customer.get("name") or card.customer.get("full_name") or card.customer["inn"],
        )
        if card.customer.get("full_name") and not organization.full_name:
            organization.full_name = card.customer["full_name"]
        if card.customer.get("region") and not organization.region:
            organization.region = card.customer["region"]
        defaults = {**defaults, "customer_id": organization.id}

    origin_result = await session.execute(
        select(TenderOrigin).where(
            TenderOrigin.source_id == source.id, TenderOrigin.external_id == card.external_id
        )
    )
    origin = origin_result.scalar_one_or_none()

    tender: Tender | None = None
    created = False

    if origin is not None:
        tender = await session.get(Tender, origin.tender_id)
    elif card.registry_number:
        result = await session.execute(select(Tender).where(Tender.registry_number == card.registry_number))
        tender = result.scalar_one_or_none()

    before_snapshot: dict = {}
    if tender is None:
        tender = Tender(registry_number=card.registry_number or f"{source_code}:{card.external_id}", **defaults)
        session.add(tender)
        await session.flush()
        created = True
        changed_fields = [field for field in TRACKED_FIELDS if getattr(tender, field, None) is not None]
    else:
        before_snapshot = _snapshot(tender)
        before = before_snapshot
        for field, value in defaults.items():
            # A missing value in a source payload is not evidence that the
            # previously known value disappeared. Keep the last known fact;
            # explicit negative values (False/0/empty string) remain writable.
            if value is not None:
                setattr(tender, field, value)
        after = _snapshot(tender)
        changed_fields = [f for f in TRACKED_FIELDS if before.get(f) != after.get(f)]

    watch_changes = [_WATCH_FIELD_LABELS.get(field, field) for field in changed_fields]

    if origin is None:
        is_first_origin = (
            await session.execute(select(TenderOrigin).where(TenderOrigin.tender_id == tender.id))
        ).first() is None
        origin = TenderOrigin(
            tender_id=tender.id,
            source_id=source.id,
            external_id=card.external_id,
            is_primary=is_first_origin,
            raw_payload=card.data,
        )
        session.add(origin)
    else:
        origin.fetched_at = datetime.now(timezone.utc)
        origin.raw_payload = card.data

    if created or changed_fields:
        version_count = (
            await session.execute(select(TenderVersion).where(TenderVersion.tender_id == tender.id))
        ).scalars().all()
        session.add(
            TenderVersion(
                tender_id=tender.id,
                version_number=len(version_count) + 1,
                snapshot=_snapshot(tender),
            )
        )
        for field in changed_fields:
            session.add(
                TenderChange(
                    tender_id=tender.id,
                    kind=ChangeKind.CREATED if created else ChangeKind.FIELD_UPDATED,
                    field_name=field,
                    old_value=before_snapshot.get(field),
                    new_value=_snapshot(tender).get(field),
                    source_id=source.id,
                )
            )

    if card.documents:
        added_documents = await _sync_documents(session, tender_id=tender.id, documents=card.documents)
        watch_changes.extend(f"добавлен документ: {name}" for name in added_documents)

    if card.lots:
        lot_change_messages = await _sync_lots(session, tender_id=tender.id, lots=card.lots)
        watch_changes.extend(lot_change_messages)

    if not created and watch_changes:
        await _notify_favorite_watchers(session, tender_id=tender.id, changed_items=watch_changes)

    await session.flush()
    return UpsertResult(tender=tender, created=created, changed_fields=changed_fields)


async def _sync_documents(session: AsyncSession, *, tender_id: uuid.UUID, documents: list[dict]) -> list[str]:
    """Сохраняет новые вложения и версии, включая изменения метаданных по прежнему URL."""
    existing_docs = (
        await session.execute(
            select(TenderDocument).where(TenderDocument.tender_id == tender_id)
        )
    ).scalars().all()
    existing_by_url: dict[str, TenderDocument] = {}
    latest_by_name: dict[str, TenderDocument] = {}
    for row in existing_docs:
        by_url = existing_by_url.get(row.file_url)
        if by_url is None or row.version_number > by_url.version_number:
            existing_by_url[row.file_url] = row
        key = (row.file_name or "").strip().casefold()
        current = latest_by_name.get(key)
        if current is None or row.version_number > current.version_number:
            latest_by_name[key] = row

    added_names: list[str] = []
    for doc in documents:
        url = doc.get("url")
        file_name = doc.get("file_name") or "Документ без названия"
        if not url:
            continue

        source_size = doc.get("file_size")
        source_date = doc.get("doc_date")
        source_description = doc.get("doc_description")
        same_url = existing_by_url.get(url)
        if same_url is not None:
            metadata_changed = (
                (source_size is not None and same_url.source_file_size != source_size)
                or (source_date is not None and same_url.source_document_date != source_date)
                or (source_description is not None and same_url.source_description != source_description)
                or file_name != same_url.file_name
            )
            if not metadata_changed:
                continue
            previous = same_url
        else:
            previous = latest_by_name.get(file_name.strip().casefold())

        version_number = (previous.version_number + 1) if previous else 1
        if previous is not None:
            previous.is_current = False

        new_document = TenderDocument(
            id=uuid.uuid4(),
            tender_id=tender_id,
            file_name=file_name,
            file_url=url,
            document_type=doc.get("doc_kind_name"),
            version_number=version_number,
            previous_version_id=previous.id if previous else None,
            is_current=True,
            source_file_size=source_size,
            source_document_date=source_date,
            source_description=source_description,
        )
        session.add(new_document)
        session.add(TenderChange(
            tender_id=tender_id,
            kind=ChangeKind.DOCUMENT_ADDED,
            field_name="document_version" if previous else "document",
            old_value=f"v{previous.version_number}" if previous else None,
            new_value=f"v{version_number}: {file_name}",
        ))
        existing_by_url[url] = new_document
        latest_by_name[file_name.strip().casefold()] = new_document
        added_names.append(file_name)
    return added_names

async def _sync_lots(session: AsyncSession, *, tender_id: uuid.UUID, lots: list[dict]) -> list[str]:
    """
    Сохраняет TenderLot по каждой позиции/лоту из card.lots. Для 44-ФЗ это
    строки purchaseObjectsInfo, для 223-ФЗ — верхний уровень lots/lotData;
    вложенные lotItems 223-ФЗ хранятся в TenderLot.items как отдельный список
    с нормализованными полями и исходным XML-представлением.

    Идемпотентно по (tender_id, lot_number): повторный sync не создаёт
    дубликаты. При изменении вложенного состава lotItems обновляет JSON и
    добавляет запись TenderChange.
    """
    existing_numbers = {
        row[0]
        for row in (
            await session.execute(select(TenderLot.lot_number).where(TenderLot.tender_id == tender_id))
        ).all()
    }
    added_lots: list[str] = []
    for lot in lots:
        if lot["lot_number"] in existing_numbers:
            existing = (await session.execute(
                select(TenderLot).where(
                    TenderLot.tender_id == tender_id,
                    TenderLot.lot_number == lot["lot_number"],
                )
            )).scalar_one_or_none()
            if existing is not None:
                changed_labels: list[str] = []
                for field, label in (
                    ("subject", "предмет"),
                    ("procurement_category", "категория"),
                    ("nmck", "НМЦК"),
                    ("okpd2", "ОКПД2"),
                    ("ktru", "КТРУ"),
                    ("quantity", "количество"),
                    ("unit", "единица измерения"),
                ):
                    value = lot.get(field)
                    if value is not None and getattr(existing, field) != value:
                        old_value = getattr(existing, field)
                        setattr(existing, field, value)
                        session.add(TenderChange(
                            tender_id=tender_id,
                            kind=ChangeKind.FIELD_UPDATED,
                            field_name=f"lot_{field}_updated",
                            old_value=str(old_value) if old_value is not None else None,
                            new_value=str(value),
                        ))
                        changed_labels.append(label)

                # Для 223-ФЗ один лот может включать несколько lotItems.
                # Обновляем полный состав и отражаем его в истории изменений.
                if lot.get("items") is not None and existing.items != lot["items"]:
                    existing.items = lot["items"]
                    session.add(TenderChange(
                        tender_id=tender_id,
                        kind=ChangeKind.FIELD_UPDATED,
                        field_name="lot_items_updated",
                        new_value=f"{lot['lot_number']}: обновлён состав позиций ({len(lot['items'])})",
                    ))
                    changed_labels.append("состав товарных позиций")

                if changed_labels:
                    added_lots.append(
                        f"обновлена позиция {lot['lot_number']}: " + ", ".join(changed_labels)
                    )
            continue
        session.add(
            TenderLot(
                tender_id=tender_id,
                lot_number=lot["lot_number"],
                subject=lot["subject"],
                procurement_category=lot.get("procurement_category"),
                nmck=lot.get("nmck"),
                okpd2=lot.get("okpd2"),
                ktru=lot.get("ktru"),
                quantity=lot.get("quantity"),
                unit=lot.get("unit"),
                items=lot.get("items"),
            )
        )
        session.add(TenderChange(
            tender_id=tender_id,
            kind=ChangeKind.FIELD_UPDATED,
            field_name="lot_added",
            new_value=f"{lot['lot_number']}: {lot['subject']}",
        ))
        existing_numbers.add(lot["lot_number"])
        added_lots.append(f"добавлена позиция {lot['lot_number']}: {lot['subject']}")
    return added_lots



def _organization_text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


async def _sync_protocol_participants(
    session: AsyncSession, *, tender: Tender, protocol: dict
) -> None:
    """Создаёт агрегированные связи поставщиков из раскрытых полей XML 223-ФЗ.

    В одной закупке участник может подать заявки по нескольким лотам.
    tender_participants хранит одну строку на организацию и закупку, а
    подробности по каждому лоту остаются в TenderProtocol.applications.
    """
    grouped: dict[str, dict] = {}
    is_final = protocol.get("is_final") is True
    for application in protocol.get("applications") or []:
        supplier = application.get("supplier") or {}
        if not isinstance(supplier, dict):
            continue
        supplier = supplier.get("mainInfo") if isinstance(supplier.get("mainInfo"), dict) else supplier
        inn = str(supplier.get("inn") or "").strip()
        name = str(supplier.get("name") or supplier.get("fullName") or supplier.get("shortName") or "").strip()
        if not name or not (len(inn) in (10, 12) and inn.isdigit()):
            # Не создаём организацию с выдуманным названием или неполным ИНН.
            continue

        record = grouped.setdefault(inn, {
            "supplier": supplier,
            "prices": [],
            "ranks": [],
            "is_winner": False,
            "is_disqualified": False,
            "is_lost": False,
        })
        price = next(
            (application.get(key) for key in ("final_price", "price", "last_price") if application.get(key) is not None),
            None,
        )
        if price is not None:
            record["prices"].append(float(price))
        if application.get("rating") is not None:
            record["ranks"].append(int(application["rating"]))
        winner = is_final and (
            application.get("is_winner") is True
            or (application.get("rating") == 1 and application.get("admitted") is True)
        )
        record["is_winner"] = record["is_winner"] or winner
        record["is_disqualified"] = record["is_disqualified"] or application.get("admitted") is False
        record["is_lost"] = record["is_lost"] or (
            is_final and application.get("rating") is not None and application["rating"] > 1
        )

    winner_organization_ids: set[uuid.UUID] = set()
    for inn, record in grouped.items():
        supplier = record["supplier"]
        organization_result = await session.execute(
            select(Organization)
            .where(Organization.inn == inn)
            .order_by(Organization.created_at.asc())
            .limit(1)
        )
        organization = organization_result.scalar_one_or_none()
        if organization is None:
            organization = Organization(
                inn=inn,
                name=str(supplier.get("name") or supplier.get("fullName") or supplier.get("shortName"))[:512],
                full_name=str(supplier.get("fullName") or supplier.get("name") or "")[:4000] or None,
                kpp=(_organization_text(supplier.get("kpp")) or "")[:9] or None,
                ogrn=(_organization_text(supplier.get("ogrn")) or "")[:15] or None,
                region=(_organization_text(supplier.get("region")) or "")[:128] or None,
                legal_address=_organization_text(supplier.get("address") or supplier.get("legalAddress")),
                role=OrganizationRole.SUPPLIER,
            )
            session.add(organization)
            await session.flush()
        else:
            if organization.role == OrganizationRole.CUSTOMER:
                organization.role = OrganizationRole.BOTH
            if not organization.kpp and supplier.get("kpp"):
                organization.kpp = _organization_text(supplier["kpp"])[:9]
            if not organization.ogrn and supplier.get("ogrn"):
                organization.ogrn = _organization_text(supplier["ogrn"])[:15]
            if not organization.full_name and supplier.get("fullName"):
                organization.full_name = str(supplier["fullName"])[:4000]

        if record["is_winner"]:
            result = ParticipantResult.WON
            winner_organization_ids.add(organization.id)
        elif record["is_lost"]:
            result = ParticipantResult.LOST
        elif record["is_disqualified"]:
            result = ParticipantResult.DISQUALIFIED
        else:
            result = ParticipantResult.PENDING

        bid_price = sum(record["prices"]) if record["prices"] else None
        rank = min(record["ranks"]) if record["ranks"] else None
        participant_result = await session.execute(
            select(TenderParticipant)
            .where(
                TenderParticipant.tender_id == tender.id,
                TenderParticipant.organization_id == organization.id,
            )
            .limit(1)
        )
        participant = participant_result.scalar_one_or_none()
        if participant is None:
            session.add(TenderParticipant(
                tender_id=tender.id,
                organization_id=organization.id,
                bid_price=bid_price,
                rank=rank,
                result=result,
            ))
        else:
            if bid_price is not None:
                participant.bid_price = bid_price
            if rank is not None:
                participant.rank = rank
            if is_final or result != ParticipantResult.PENDING:
                participant.result = result

    # Одна карточка закупки может иметь несколько победителей по разным
    # лотам. Единственного winner_organization назначаем только если он один.
    if is_final and len(winner_organization_ids) == 1:
        tender.winner_organization_id = next(iter(winner_organization_ids))
    elif is_final and len(winner_organization_ids) > 1:
        tender.winner_organization_id = None


async def apply_protocol(
    session: AsyncSession, protocol: dict, *, source_code: str = "eis"
) -> Tender | None:
    """Сохраняет протокол или его исходный payload до появления закупки."""
    purchase_number = str(protocol.get("purchase_number") or "").strip() or None
    raw_data = protocol.get("raw_data") or protocol
    identity_hash = hashlib.sha256(
        json.dumps(raw_data, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()

    result = await session.execute(
        select(Tender).where(Tender.registry_number == purchase_number)
    ) if purchase_number else None
    tender = result.scalar_one_or_none() if result is not None else None
    if tender is None:
        unmatched = await session.execute(
            select(UnmatchedProtocol).where(
                UnmatchedProtocol.source_code == source_code,
                UnmatchedProtocol.identity_hash == identity_hash,
            )
        )
        if unmatched.scalar_one_or_none() is None:
            session.add(UnmatchedProtocol(
                source_code=source_code,
                purchase_number=purchase_number,
                source_document_guid=protocol.get("source_document_guid"),
                source_type_code=protocol.get("source_type_code"),
                protocol_number=protocol.get("protocol_number"),
                protocol_type=protocol.get("protocol_type") or "unknown",
                published_at=_parse_protocol_dt(protocol.get("protocol_date")),
                identity_hash=identity_hash,
                raw_data=raw_data,
            ))
            await session.flush()
        return None

    # Если этот документ ранее был сохранён как несопоставленный, удаляем
    # промежуточную запись только после успешного нахождения закупки.
    unmatched = await session.execute(
        select(UnmatchedProtocol).where(
            UnmatchedProtocol.source_code == source_code,
            UnmatchedProtocol.identity_hash == identity_hash,
        )
    )
    stale_unmatched = unmatched.scalar_one_or_none()
    if stale_unmatched is not None:
        await session.delete(stale_unmatched)

    protocol_type = protocol.get("protocol_type") or "final"
    is_final = protocol.get("is_final") is True or protocol_type == "final" or "protocol_type" not in protocol
    changed = False
    watch_changes: list[str] = []

    # Промежуточные протоколы, PAEP и отмены не должны перезаписывать
    # итоговую цену/количество участников закупки.
    if is_final and protocol.get("final_price") is not None and tender.final_price != protocol["final_price"]:
        old_value = str(tender.final_price) if tender.final_price is not None else None
        tender.final_price = protocol["final_price"]
        session.add(TenderChange(
            tender_id=tender.id, kind=ChangeKind.FIELD_UPDATED,
            field_name="final_price", old_value=old_value, new_value=str(protocol["final_price"]),
        ))
        watch_changes.append(_WATCH_FIELD_LABELS["final_price"])
        changed = True

    if (
        is_final
        and protocol.get("participants_count") is not None
        and tender.participants_count != protocol["participants_count"]
    ):
        old_value = str(tender.participants_count) if tender.participants_count is not None else None
        tender.participants_count = protocol["participants_count"]
        session.add(TenderChange(
            tender_id=tender.id, kind=ChangeKind.FIELD_UPDATED,
            field_name="participants_count", old_value=old_value,
            new_value=str(protocol["participants_count"]),
        ))
        watch_changes.append(_WATCH_FIELD_LABELS["participants_count"])
        changed = True

    protocol_date = _parse_protocol_dt(protocol.get("protocol_date"))
    # purchaseProtocol 223-ФЗ может содержать фактическое время процедуры.
    # Не подменяем его датой публикации протокола и не очищаем значение,
    # если конкретная форма XML это поле не передала.
    procedure_date_raw = protocol.get("procedure_date")
    procedure_date = _parse_protocol_dt(procedure_date_raw) if procedure_date_raw else None
    if procedure_date is not None:
        procedure_date_has_time = len(str(procedure_date_raw)) > 10 and "T" in str(procedure_date_raw)
        if (
            tender.procedure_date != procedure_date
            or tender.procedure_date_has_time != procedure_date_has_time
        ):
            old_value = tender.procedure_date.isoformat() if tender.procedure_date else None
            tender.procedure_date = procedure_date
            tender.procedure_date_has_time = procedure_date_has_time
            session.add(TenderChange(
                tender_id=tender.id, kind=ChangeKind.FIELD_UPDATED,
                field_name="procedure_date", old_value=old_value,
                new_value=procedure_date.isoformat(),
            ))
            watch_changes.append(_WATCH_FIELD_LABELS["procedure_date"])
            changed = True

    source_guid = protocol.get("source_document_guid")
    if source_guid:
        existing_result = await session.execute(
            select(TenderProtocol).where(
                TenderProtocol.tender_id == tender.id,
                TenderProtocol.source_document_guid == source_guid,
            )
        )
    else:
        protocol_identity = [
            TenderProtocol.tender_id == tender.id,
            TenderProtocol.protocol_type == protocol_type,
            TenderProtocol.protocol_number == protocol.get("protocol_number"),
        ]
        source_type_code = protocol.get("source_type_code")
        protocol_identity.append(
            TenderProtocol.source_type_code == source_type_code
            if source_type_code else TenderProtocol.source_type_code.is_(None)
        )
        # Если ЕИС не передала ни GUID, ни номер протокола, дата публикации
        # становится частью ключа. Иначе разные безномерные документы одного
        # типа по одной закупке ошибочно схлопывались в одну строку.
        if not protocol.get("protocol_number"):
            published_identity = _parse_protocol_dt(protocol.get("protocol_date"))
            protocol_identity.append(
                TenderProtocol.published_at == published_identity
                if published_identity is not None else TenderProtocol.published_at.is_(None)
            )
        existing_result = await session.execute(
            select(TenderProtocol).where(*protocol_identity)
            .order_by(TenderProtocol.published_at.desc()).limit(1)
        )
    protocol_row = existing_result.scalar_one_or_none()

    values = {
        "protocol_type": protocol_type,
        "protocol_number": protocol.get("protocol_number"),
        "published_at": protocol_date,
        "file_url": protocol.get("file_url") or (
            (protocol.get("attachments") or [{}])[0].get("url")
            if protocol.get("attachments") else None
        ),
        "source_document_type": protocol.get("source_document_type"),
        "source_document_guid": source_guid,
        "source_type_code": protocol.get("source_type_code"),
        "source_type_name": protocol.get("source_type_name"),
        "cancellation_reason": protocol.get("cancellation_reason"),
        "cancellation_date": _parse_protocol_dt(protocol.get("cancellation_date")),
        "attachments": protocol.get("attachments") or [],
        "lots": protocol.get("lots") or [],
        "raw_data": protocol.get("raw_data"),
        "commission_members": protocol.get("commission_members") or [],
        "applications": protocol.get("applications") or [],
    }

    old_protocol_value = None
    if protocol_row is None:
        protocol_row = TenderProtocol(tender_id=tender.id, **values)
        session.add(protocol_row)
        protocol_changed = True
    else:
        old_protocol_value = protocol_row.protocol_number or (
            protocol_row.published_at.isoformat() if protocol_row.published_at else None
        )
        protocol_changed = any(getattr(protocol_row, key) != value for key, value in values.items())
        for key, value in values.items():
            setattr(protocol_row, key, value)

    if protocol_type != "cancellation":
        old_winner_id = tender.winner_organization_id
        await _sync_protocol_participants(session, tender=tender, protocol=protocol)
        if old_winner_id != tender.winner_organization_id:
            old_winner = await session.get(Organization, old_winner_id) if old_winner_id else None
            new_winner = (
                await session.get(Organization, tender.winner_organization_id)
                if tender.winner_organization_id else None
            )
            session.add(TenderChange(
                tender_id=tender.id,
                kind=ChangeKind.FIELD_UPDATED,
                field_name="winner_organization",
                old_value=old_winner.name if old_winner else None,
                new_value=new_winner.name if new_winner else None,
            ))
            watch_changes.append(_WATCH_FIELD_LABELS["winner_organization"])
            changed = True

    # Вложения протокола становятся обычными документами закупки и проходят
    # тот же конвейер извлечения текста/индексации, что и документы извещения.
    attachments = protocol.get("attachments") or []
    if attachments:
        await _sync_documents(session, tender_id=tender.id, documents=attachments)

    if protocol_changed:
        watch_changes.append(_WATCH_FIELD_LABELS["protocol"])
        session.add(TenderChange(
            tender_id=tender.id,
            kind=ChangeKind.FIELD_UPDATED,
            field_name="protocol",
            old_value=old_protocol_value,
            new_value=protocol.get("protocol_number") or (
                protocol_date.isoformat() if protocol_date else protocol_type
            ),
        ))

    if watch_changes:
        await _notify_favorite_watchers(session, tender_id=tender.id, changed_items=watch_changes)

    if changed or protocol_changed or attachments:
        await session.flush()
    return tender


def _parse_protocol_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
    except ValueError:
        return None
