"""
Реальный тест дедупликации (п.5 ТЗ) против настоящего Postgres — не мок,
не SQLite-заглушка.

Сценарий: одна и та же закупка (один registry_number) "приходит" из двух
разных источников (существующие в реестре коды "eis" и "open_data_gov").
Ожидаем: один Tender, два TenderOrigin, корректная история изменений.
"""

from datetime import datetime, timezone
import uuid

import pytest
from sqlalchemy import select

from app.connectors.base import RawTenderCard
from app.models import Account, AccountMember, AccountRole, ChangeKind, ElectronicPlatform, Notification, Tender, TenderChange, TenderDocument, TenderFavorite, TenderLaw, TenderLot, TenderOrigin, TenderVersion, User
from app.services.dedup import apply_protocol, upsert_tender_from_card

REGISTRY_NUMBER = "TEST-0000000000000001"


def _card(external_id: str, title: str) -> RawTenderCard:
    return RawTenderCard(
        external_id=external_id,
        registry_number=REGISTRY_NUMBER,
        data={"raw": "payload"},
        fetched_at=datetime.now(timezone.utc),
    )


@pytest.mark.asyncio
async def test_same_registry_number_from_two_sources_merges_into_one_tender(db_session):
    defaults = {"title": "Поставка оборудования", "subject": "Поставка компьютерного оборудования", "law": TenderLaw.FZ_44}

    result_a = await upsert_tender_from_card(
        db_session, source_code="eis", card=_card("eis-ext-1", "A"), defaults=defaults
    )
    assert result_a.created is True

    result_b = await upsert_tender_from_card(
        db_session, source_code="open_data_gov", card=_card("od-ext-1", "B"), defaults=defaults
    )
    assert result_b.created is False
    assert result_b.tender.id == result_a.tender.id

    tenders = (
        await db_session.execute(select(Tender).where(Tender.registry_number == REGISTRY_NUMBER))
    ).scalars().all()
    assert len(tenders) == 1

    origins = (
        await db_session.execute(select(TenderOrigin).where(TenderOrigin.tender_id == tenders[0].id))
    ).scalars().all()
    assert len(origins) == 2
    assert sum(1 for o in origins if o.is_primary) == 1


@pytest.mark.asyncio
async def test_repeated_upsert_same_source_is_idempotent(db_session):
    defaults = {"title": "Поставка оборудования", "subject": "Поставка компьютерного оборудования", "law": TenderLaw.FZ_44}

    first = await upsert_tender_from_card(
        db_session, source_code="eis", card=_card("eis-ext-2", "A"), defaults=defaults
    )
    second = await upsert_tender_from_card(
        db_session, source_code="eis", card=_card("eis-ext-2", "A"), defaults=defaults
    )

    assert first.tender.id == second.tender.id
    assert second.created is False
    assert second.changed_fields == []  # данные не изменились — новой версии/изменений не создано

    origins = (
        await db_session.execute(select(TenderOrigin).where(TenderOrigin.tender_id == first.tender.id))
    ).scalars().all()
    assert len(origins) == 1  # повторный забор той же (source, external_id) не плодит новый origin


@pytest.mark.asyncio
async def test_field_change_is_recorded_as_new_version(db_session):
    defaults_v1 = {"title": "Старое название", "subject": "Предмет закупки", "law": TenderLaw.FZ_44}
    defaults_v2 = {"title": "Новое название", "subject": "Предмет закупки", "law": TenderLaw.FZ_44}

    r1 = await upsert_tender_from_card(
        db_session, source_code="eis", card=_card("eis-ext-3", "A"), defaults=defaults_v1
    )
    r2 = await upsert_tender_from_card(
        db_session, source_code="eis", card=_card("eis-ext-3", "A"), defaults=defaults_v2
    )

    assert r2.changed_fields == ["title"]
    title_change = (
        await db_session.execute(
            select(TenderChange).where(
                TenderChange.tender_id == r1.tender.id,
                TenderChange.field_name == "title",
                TenderChange.kind == ChangeKind.FIELD_UPDATED,
            )
        )
    ).scalar_one()
    assert title_change.old_value == "Старое название"
    assert title_change.new_value == "Новое название"

    versions = (
        await db_session.execute(select(TenderVersion).where(TenderVersion.tender_id == r1.tender.id))
    ).scalars().all()
    assert len(versions) == 2  # версия при создании + версия при изменении title


@pytest.mark.asyncio
async def test_documents_from_card_are_synced_and_deduplicated_by_url(db_session):
    """
    card.documents (реально заполняется EisConnector из attachmentsInfo
    извещения, см. app/connectors/eis.py) должен создавать TenderDocument,
    а при повторном заборе того же извещения (новая версия в ЕИС) —
    не плодить дубликаты по одному и тому же file_url.
    """
    defaults = {"title": "Поставка оборудования", "subject": "Предмет закупки", "law": TenderLaw.FZ_44}
    documents_v1 = [
        {
            "file_name": "n861325_НМЦК.xls",
            "url": "https://zakupki.gov.ru/.../file.html?uid=AAA",
            "file_size": 48640,
            "doc_kind_name": "Обоснование начальной (максимальной) цены контракта",
        },
        {
            "file_name": "n861325_Техзадание.docx",
            "url": "https://zakupki.gov.ru/.../file.html?uid=BBB",
            "file_size": 18651,
            "doc_kind_name": "Описание объекта закупки",
        },
    ]

    def _card_with_docs(external_id: str, documents: list[dict]) -> RawTenderCard:
        return RawTenderCard(
            external_id=external_id,
            registry_number="TEST-DOCS-0000000001",
            data={"raw": "payload"},
            fetched_at=datetime.now(timezone.utc),
            documents=documents,
        )

    result = await upsert_tender_from_card(
        db_session, source_code="eis", card=_card_with_docs("eis-ext-docs", documents_v1), defaults=defaults
    )

    docs = (
        await db_session.execute(select(TenderDocument).where(TenderDocument.tender_id == result.tender.id))
    ).scalars().all()
    assert len(docs) == 2
    assert {d.file_name for d in docs} == {"n861325_НМЦК.xls", "n861325_Техзадание.docx"}
    assert all(d.is_indexed is False for d in docs)  # OCR здесь не запускается — отдельная Celery-задача

    # новая версия извещения: тот же документ (тот же url) + один новый
    documents_v2 = documents_v1 + [
        {
            "file_name": "n861325_Проект_Контракта.docx",
            "url": "https://zakupki.gov.ru/.../file.html?uid=CCC",
            "file_size": 37423,
            "doc_kind_name": "Проект контракта",
        }
    ]
    await upsert_tender_from_card(
        db_session, source_code="eis", card=_card_with_docs("eis-ext-docs", documents_v2), defaults=defaults
    )

    docs_after = (
        await db_session.execute(select(TenderDocument).where(TenderDocument.tender_id == result.tender.id))
    ).scalars().all()
    assert len(docs_after) == 3  # не 5 — два старых url не продублированы
    changes = (
        await db_session.execute(
            select(TenderChange).where(TenderChange.tender_id == result.tender.id, TenderChange.field_name == "document")
        )
    ).scalars().all()
    assert len(changes) == 3


@pytest.mark.asyncio
async def test_platform_source_url_and_security_amounts_are_persisted(db_session):
    """
    Регрессия на реальный баг (найден 2026-11-27, правки пользователя п.4.2
    и п.5): connector.extract_tender_defaults() давал platform_name/
    platform_url/source_url/contract_security_amount, но upsert_tender_-
    from_card их игнорировал — ElectronicPlatform никогда не создавался,
    а source_url оставался мёртвым полем. Теперь проверяем, что:
    - platform_name/platform_url резолвятся в реальный ElectronicPlatform
      (идемпотентно — повторный апсерт не плодит вторую площадку с тем же
      именем);
    - source_url и contract_security_amount реально долетают до Tender;
    - has_time-флаги сохраняются как есть (honest: источник дал время или
      нет).
    """
    defaults = {
        "title": "Поставка оборудования",
        "subject": "Предмет закупки",
        "law": TenderLaw.FZ_44,
        "platform_name": "РОСЭЛТОРГ (АО«ЕЭТП»)",
        "platform_url": "http://roseltorg.ru",
        "source_url": "https://zakupki.gov.ru/epz/order/notice/ea44/view/common-info.html?regNumber=TEST-PLATFORM-1",
        "contract_security_amount": 123456.79,
        "bid_security_amount": None,
        "procedure_date_has_time": True,
        "results_date_has_time": False,
    }

    result = await upsert_tender_from_card(
        db_session,
        source_code="eis",
        card=RawTenderCard(
            external_id="eis-ext-platform",
            registry_number="TEST-PLATFORM-0000000001",
            data={"raw": "payload"},
            fetched_at=datetime.now(timezone.utc),
        ),
        defaults=defaults,
    )

    tender = result.tender
    assert tender.source_url == defaults["source_url"]
    assert tender.contract_security_amount == 123456.79
    assert tender.bid_security_amount is None
    assert tender.procedure_date_has_time is True
    assert tender.results_date_has_time is False

    platforms = (
        await db_session.execute(select(ElectronicPlatform).where(ElectronicPlatform.name == defaults["platform_name"]))
    ).scalars().all()
    assert len(platforms) == 1
    assert tender.platform_id == platforms[0].id
    assert platforms[0].url == "http://roseltorg.ru"

    # Повторный забор той же закупки (например, вторая площадка с тем же
    # именем в другой закупке) не должен плодить дубликат ElectronicPlatform.
    await upsert_tender_from_card(
        db_session,
        source_code="eis",
        card=RawTenderCard(
            external_id="eis-ext-platform-2",
            registry_number="TEST-PLATFORM-0000000002",
            data={"raw": "payload"},
            fetched_at=datetime.now(timezone.utc),
        ),
        defaults={**defaults, "source_url": "https://zakupki.gov.ru/.../TEST-PLATFORM-2"},
    )
    platforms_after = (
        await db_session.execute(select(ElectronicPlatform).where(ElectronicPlatform.name == defaults["platform_name"]))
    ).scalars().all()
    assert len(platforms_after) == 1


@pytest.mark.asyncio
async def test_lots_from_card_are_synced_and_deduplicated_by_lot_number(db_session):
    """
    card.lots (реально заполняется EisConnector из purchaseObjectsInfo/
    notDrugPurchaseObjectsInfo извещения, см.
    app/connectors/eis.py:_parse_purchase_objects) должен создавать
    TenderLot, а при повторном заборе того же извещения — не плодить
    дубликаты по одному и тому же lot_number.
    """
    defaults = {"title": "Поставка расходников", "subject": "Предмет закупки", "law": TenderLaw.FZ_44}
    lots_v1 = [
        {"lot_number": "1", "subject": "Пакет для медотходов", "okpd2": "21.20.23.199", "ktru": "21.20.23.199-00000068", "quantity": 95000.0, "unit": "шт", "nmck": 194750.00},
        {"lot_number": "2", "subject": "Пакет для медотходов (малый)", "okpd2": "21.20.23.199", "ktru": "21.20.23.199-00000070", "quantity": 20000.0, "unit": "шт", "nmck": 22000.00},
    ]

    def _card_with_lots(external_id: str, lots: list[dict]) -> RawTenderCard:
        return RawTenderCard(
            external_id=external_id,
            registry_number="TEST-LOTS-0000000001",
            data={"raw": "payload"},
            fetched_at=datetime.now(timezone.utc),
            lots=lots,
        )

    result = await upsert_tender_from_card(
        db_session, source_code="eis", card=_card_with_lots("eis-ext-lots", lots_v1), defaults=defaults
    )

    lots = (
        await db_session.execute(select(TenderLot).where(TenderLot.tender_id == result.tender.id))
    ).scalars().all()
    assert len(lots) == 2
    assert {l.subject for l in lots} == {"Пакет для медотходов", "Пакет для медотходов (малый)"}

    # Повторный забор того же извещения (например, новая версия в ЕИС) не
    # должен задублировать уже известные позиции по lot_number.
    await upsert_tender_from_card(
        db_session, source_code="eis", card=_card_with_lots("eis-ext-lots", lots_v1), defaults=defaults
    )
    lots_after = (
        await db_session.execute(select(TenderLot).where(TenderLot.tender_id == result.tender.id))
    ).scalars().all()
    assert len(lots_after) == 2
    lot_changes = (
        await db_session.execute(
            select(TenderChange).where(TenderChange.tender_id == result.tender.id, TenderChange.field_name == "lot_added")
        )
    ).scalars().all()
    assert len(lot_changes) == 2


@pytest.mark.asyncio
async def test_favorite_watchers_receive_notifications_when_tender_changes(db_session):
    account = Account(name=f"Watch account {uuid.uuid4().hex[:8]}")
    user = User(
        email=f"watch-{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="not-used-in-this-test",
    )
    db_session.add_all([account, user])
    await db_session.flush()
    db_session.add(AccountMember(account_id=account.id, user_id=user.id, role=AccountRole.MEMBER))

    defaults_v1 = {"title": "Старая закупка", "subject": "Поставка оборудования", "law": TenderLaw.FZ_44}
    first = await upsert_tender_from_card(
        db_session, source_code="eis", card=_card("watch-ext-1", "A"), defaults=defaults_v1
    )
    db_session.add(TenderFavorite(account_id=account.id, tender_id=first.tender.id))
    await db_session.flush()

    defaults_v2 = {**defaults_v1, "title": "Обновлённая закупка"}
    await upsert_tender_from_card(
        db_session, source_code="eis", card=_card("watch-ext-1", "A"), defaults=defaults_v2
    )
    await db_session.flush()

    notifications = (
        await db_session.execute(
            select(Notification).where(
                Notification.account_id == account.id,
                Notification.user_id == user.id,
                Notification.related_tender_id == first.tender.id,
            )
        )
    ).scalars().all()
    assert len(notifications) == 1
    assert notifications[0].title == "Обновление закупки в наблюдении"
    assert "название закупки" in notifications[0].body


@pytest.mark.asyncio
async def test_223_protocol_procedure_date_updates_tender_schedule(db_session):
    defaults = {
        "title": "Поставка оборудования",
        "subject": "Поставка оборудования",
        "law": TenderLaw.FZ_223,
    }
    created = await upsert_tender_from_card(
        db_session,
        source_code="eis223",
        card=_card("eis223-procedure-date", "223"),
        defaults=defaults,
    )

    applied = await apply_protocol(db_session, {
        "purchase_number": REGISTRY_NUMBER,
        "protocol_type": "final",
        "protocol_number": "PROTO-223-1",
        "protocol_date": "2026-12-03T14:00:00+03:00",
        "procedure_date": "2026-12-02T10:30:00+03:00",
        "source_document_guid": "223-procedure-date-guid",
        "applications": [],
        "lots": [],
    })

    assert applied is created.tender
    assert applied.procedure_date is not None
    assert applied.procedure_date.isoformat().startswith("2026-12-02T10:30:00")
    assert applied.procedure_date_has_time is True
