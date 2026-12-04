"""
Реальный найденный баг (2026-12-03, правки пользователя "ключи" — "больше
полей для фильтра в шаблоне"): frontend/src/pages/SearchTemplatesPage.jsx
сохранял ключевую фразу под filters["phrase"], а
app/services/search_monitoring.py::apply_search_template_filters читал
только filters["q"] — ключевая фраза НИ РАЗУ фактически не применялась как
фильтр, ни в фоновом мониторинге, ни в "прогнать ключ" (GET
/api/search-templates/{id}/tenders). Этот файл проверяет:
1. Фикс этого бага — и что уже существующие в базе шаблоны со старым ключом
   "phrase" тоже продолжают работать (обратная совместимость).
2. Новые поля, которые apply_search_template_filters теперь поддерживает:
   okpd2 (префикс группы) и active_only (та же семантика, что у GET
   /api/tenders).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import Organization, ProcedureType, Tender, TenderLaw, TenderLot, TenderStatus
from app.services.search_monitoring import apply_search_template_filters, find_template_tenders

REGION = "ТЕСТ-КЛЮЧИ-РЕГИОН"


async def _make_tender(session, **kwargs) -> Tender:
    defaults = dict(
        title="Поставка оборудования",
        subject="Поставка компьютерного оборудования",
        law=TenderLaw.FZ_44,
        region=REGION,
    )
    defaults.update(kwargs)
    tender = Tender(**defaults)
    session.add(tender)
    await session.flush()
    return tender


async def _run(session, filters: dict) -> set[str]:
    stmt = apply_search_template_filters(select(Tender), filters)
    stmt = stmt.where(Tender.region == REGION)
    result = await session.execute(stmt)
    return {str(t.id) for t in result.scalars().all()}


@pytest.mark.asyncio
async def test_q_key_actually_filters_by_subject(db_session):
    # Реальный баг: раньше ни один из этих двух тендеров не отфильтровывался
    # по фразе, потому что фраза сохранялась под "phrase", а не "q".
    matching = await _make_tender(
        db_session, registry_number="TEST-KEYS-0000000001", subject="Капитальный ремонт кровли школы №5"
    )
    other = await _make_tender(
        db_session, registry_number="TEST-KEYS-0000000002", subject="Поставка канцелярских товаров"
    )
    await db_session.commit()

    ids = await _run(db_session, {"q": "ремонт кровли"})
    assert str(matching.id) in ids
    assert str(other.id) not in ids


@pytest.mark.asyncio
async def test_legacy_phrase_key_still_works_for_old_templates(db_session):
    # Обратная совместимость: шаблоны, сохранённые старой версией формы (до
    # фикса), хранят фразу под "phrase" — они должны продолжить работать без
    # необходимости вручную пересоздавать каждый ключ.
    matching = await _make_tender(
        db_session, registry_number="TEST-KEYS-0000000003", subject="Капитальный ремонт кровли школы №7"
    )
    await db_session.commit()

    ids = await _run(db_session, {"phrase": "ремонт кровли"})
    assert str(matching.id) in ids


@pytest.mark.asyncio
async def test_okpd2_filters_by_group_prefix(db_session):
    matching = await _make_tender(
        db_session, registry_number="TEST-KEYS-0000000004", okpd2="26.20.11.110"
    )
    other_group = await _make_tender(
        db_session, registry_number="TEST-KEYS-0000000005", okpd2="14.12.11.110"
    )
    no_code = await _make_tender(db_session, registry_number="TEST-KEYS-0000000006", okpd2=None)
    await db_session.commit()

    ids = await _run(db_session, {"okpd2": "26.20"})
    assert str(matching.id) in ids
    assert str(other_group.id) not in ids
    assert str(no_code.id) not in ids


@pytest.mark.asyncio
async def test_active_only_excludes_expired_and_closed(db_session):
    now = datetime.now(timezone.utc)
    active = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000007",
        status=TenderStatus.PUBLISHED,
        submission_end_date=now + timedelta(days=2),
    )
    expired = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000008",
        status=TenderStatus.PUBLISHED,
        submission_end_date=now - timedelta(days=2),
    )
    cancelled = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000009",
        status=TenderStatus.CANCELLED,
        submission_end_date=now + timedelta(days=10),
    )
    await db_session.commit()

    ids = await _run(db_session, {"active_only": True})
    assert str(active.id) in ids
    assert str(expired.id) not in ids
    assert str(cancelled.id) not in ids


@pytest.mark.asyncio
async def test_combined_filters_are_all_applied_together(db_session):
    # Шаблон с несколькими полями одновременно — все должны учитываться
    # (это и есть смысл "больше полей для фильтра в шаблоне").
    matching = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000010",
        subject="Капитальный ремонт кровли административного здания",
        law=TenderLaw.FZ_223,
        okpd2="43.91.19.000",
        nmck=5_000_000,
        status=TenderStatus.PUBLISHED,
    )
    wrong_law = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000011",
        subject="Капитальный ремонт кровли склада",
        law=TenderLaw.FZ_44,
        okpd2="43.91.19.000",
        nmck=5_000_000,
        status=TenderStatus.PUBLISHED,
    )
    too_cheap = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000012",
        subject="Капитальный ремонт кровли гаража",
        law=TenderLaw.FZ_223,
        okpd2="43.91.19.000",
        nmck=100_000,
        status=TenderStatus.PUBLISHED,
    )
    await db_session.commit()

    ids = await _run(
        db_session,
        {"q": "ремонт кровли", "law": "223-ФЗ", "okpd2": "43.91", "min_nmck": 1_000_000, "status": "published"},
    )
    assert str(matching.id) in ids
    assert str(wrong_law.id) not in ids
    assert str(too_cheap.id) not in ids


@pytest.mark.asyncio
async def test_procedure_type_filter(db_session):
    auction = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000013",
        procedure_type=ProcedureType.ELECTRONIC_AUCTION,
    )
    single_supplier = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-0000000014",
        procedure_type=ProcedureType.SINGLE_SUPPLIER,
    )
    await db_session.commit()

    ids = await _run(db_session, {"procedure_type": "электронный аукцион"})
    assert str(auction.id) in ids
    assert str(single_supplier.id) not in ids


@pytest.mark.asyncio
async def test_customer_filter_by_inn_or_name(db_session):
    hospital = Organization(inn="6450000002", name='ГБУЗ "Областная больница №2"')
    school = Organization(inn="6450000003", name='МБОУ "Школа №9"')
    db_session.add_all([hospital, school])
    await db_session.flush()

    hospital_tender = await _make_tender(
        db_session, registry_number="TEST-KEYS-0000000015", customer_id=hospital.id
    )
    school_tender = await _make_tender(
        db_session, registry_number="TEST-KEYS-0000000016", customer_id=school.id
    )
    await db_session.commit()

    by_inn = await _run(db_session, {"customer": "6450000002"})
    assert str(hospital_tender.id) in by_inn
    assert str(school_tender.id) not in by_inn

    by_name = await _run(db_session, {"customer": "школа"})
    assert str(school_tender.id) in by_name
    assert str(hospital_tender.id) not in by_name



@pytest.mark.asyncio
async def test_profile_fulltext_uses_document_index_ids_and_does_not_require_subject_match(db_session, monkeypatch):
    # В документе закупки найден ключ, хотя в названии/предмете закупки его нет.
    document_only = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-DOC-0001",
        subject="Поставка оборудования для предприятия",
        title="Поставка оборудования",
    )
    other = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-DOC-0002",
        subject="Поставка канцелярских товаров",
        title="Канцелярия",
    )
    await db_session.commit()

    async def fake_search_template_ids(filters):
        assert filters["q"] == "насосная станция"
        return [str(document_only.id)]

    monkeypatch.setattr(
        "app.services.search_monitoring.search_template_ids",
        fake_search_template_ids,
    )
    matches = await find_template_tenders(db_session, {"q": "насосная станция"})
    assert [str(item.id) for item in matches] == [str(document_only.id)]
    assert str(other.id) not in {str(item.id) for item in matches}


@pytest.mark.asyncio
async def test_profile_exclusions_apply_without_inclusion_terms(db_session):
    allowed = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-EXC-0001",
        subject="Поставка промышленного насоса",
    )
    excluded = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-EXC-0002",
        subject="Аренда промышленного насоса",
    )
    await db_session.commit()

    matches = await find_template_tenders(
        db_session,
        {"exclude_terms": ["аренда"]},
    )
    ids = {str(item.id) for item in matches}
    assert str(allowed.id) in ids
    assert str(excluded.id) not in ids



@pytest.mark.asyncio
async def test_multiple_customer_inns_and_delivery_regions(db_session):
    customer_a = Organization(inn="6450000101", name="Заказчик А")
    customer_b = Organization(inn="6450000102", name="Заказчик Б")
    customer_c = Organization(inn="6450000103", name="Заказчик В")
    db_session.add_all([customer_a, customer_b, customer_c])
    await db_session.flush()
    a = await _make_tender(db_session, registry_number="TEST-KEYS-MULTI-01", customer_id=customer_a.id, delivery_region="Саратовская область")
    b = await _make_tender(db_session, registry_number="TEST-KEYS-MULTI-02", customer_id=customer_b.id, delivery_region="Самарская область")
    c = await _make_tender(db_session, registry_number="TEST-KEYS-MULTI-03", customer_id=customer_c.id, delivery_region="Пензенская область")
    await db_session.commit()

    ids = await _run(db_session, {
        "customer_inns": ["6450000101", "6450000102"],
        "delivery_regions": ["Саратовская", "Самарская"],
    })
    assert {str(a.id), str(b.id)} <= ids
    assert str(c.id) not in ids


@pytest.mark.asyncio
async def test_okpd2_filter_matches_lot_items(db_session):
    matching = await _make_tender(db_session, registry_number="TEST-KEYS-LOT-01", okpd2=None)
    other = await _make_tender(db_session, registry_number="TEST-KEYS-LOT-02", okpd2=None)
    db_session.add_all([
        TenderLot(
            tender_id=matching.id,
            lot_number="1",
            subject="Поставка оборудования",
            okpd2="31.01.11.110",
            items=[
                {"ordinal_number": "1", "name": "Стол", "okpd2": "31.01.11.110"},
                {"ordinal_number": "2", "name": "Насос", "okpd2": "28.13.14.110"},
            ],
        ),
        TenderLot(
            tender_id=other.id,
            lot_number="1",
            subject="Стол",
            okpd2="31.01.11.110",
            items=[{"ordinal_number": "1", "name": "Стол", "okpd2": "31.01.11.110"}],
        ),
    ])
    await db_session.commit()

    ids = await _run(db_session, {"okpd2_codes": ["28.13"]})
    assert str(matching.id) in ids
    assert str(other.id) not in ids


@pytest.mark.asyncio
async def test_security_and_sme_filters_keep_unknown_separate_from_false(db_session):
    positive = await _make_tender(
        db_session, registry_number="TEST-KEYS-TRI-01",
        sme_only=True, bid_security_required=True, contract_security_required=True,
    )
    negative = await _make_tender(
        db_session, registry_number="TEST-KEYS-TRI-02",
        sme_only=False, bid_security_required=False, contract_security_required=False,
    )
    unknown = await _make_tender(
        db_session, registry_number="TEST-KEYS-TRI-03",
        sme_only=None, bid_security_required=None, contract_security_required=None,
    )
    await db_session.commit()

    has_security = await _run(db_session, {"bid_security": "has"})
    no_security = await _run(db_session, {"bid_security": "none"})
    sme = await _run(db_session, {"sme_only": True})
    not_sme = await _run(db_session, {"sme_only": False})

    assert str(positive.id) in has_security and str(unknown.id) not in has_security
    assert str(negative.id) in no_security and str(unknown.id) not in no_security
    assert str(positive.id) in sme and str(unknown.id) not in sme
    assert str(negative.id) in not_sme and str(unknown.id) not in not_sme


@pytest.mark.asyncio
async def test_advance_filter_does_not_treat_missing_as_zero(db_session):
    with_advance = await _make_tender(db_session, registry_number="TEST-KEYS-ADV-01", advance_percent=30)
    without_advance_data = await _make_tender(db_session, registry_number="TEST-KEYS-ADV-02", advance_percent=None)
    await db_session.commit()

    ids = await _run(db_session, {"advance_percent_min": 20})
    assert str(with_advance.id) in ids
    assert str(without_advance_data.id) not in ids



@pytest.mark.asyncio
async def test_multiple_laws_and_procedure_types(db_session):
    auction_223 = await _make_tender(
        db_session, registry_number="TEST-KEYS-TYPES-01",
        law=TenderLaw.FZ_223, procedure_type=ProcedureType.ELECTRONIC_AUCTION,
    )
    quotation_44 = await _make_tender(
        db_session, registry_number="TEST-KEYS-TYPES-02",
        law=TenderLaw.FZ_44, procedure_type=ProcedureType.REQUEST_FOR_QUOTATIONS,
    )
    other = await _make_tender(
        db_session, registry_number="TEST-KEYS-TYPES-03",
        law=TenderLaw.FZ_44, procedure_type=ProcedureType.SINGLE_SUPPLIER,
    )
    await db_session.commit()

    ids = await _run(db_session, {
        "laws": ["223-ФЗ", "44-ФЗ"],
        "procedure_types": ["электронный аукцион", "запрос котировок"],
    })
    assert str(auction_223.id) in ids
    assert str(quotation_44.id) in ids
    assert str(other.id) not in ids


@pytest.mark.asyncio
async def test_submission_deadline_custom_date_range_includes_whole_end_day(db_session):
    from datetime import date, time

    start = datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc)
    end = datetime(2026, 12, 4, 20, 30, tzinfo=timezone.utc)
    after = datetime(2026, 12, 4, 21, 0, tzinfo=timezone.utc)
    a = await _make_tender(db_session, registry_number="TEST-KEYS-DATE-01", submission_end_date=start)
    b = await _make_tender(db_session, registry_number="TEST-KEYS-DATE-02", submission_end_date=end)
    c = await _make_tender(db_session, registry_number="TEST-KEYS-DATE-03", submission_end_date=after)
    await db_session.commit()

    ids = await _run(db_session, {
        "submission_deadline_from": "2026-12-03",
        "submission_deadline_to": "2026-12-04",
    })
    assert str(a.id) in ids
    assert str(b.id) in ids
    assert str(c.id) not in ids



@pytest.mark.asyncio
async def test_security_percentage_filters_exclude_unknown_values(db_session):
    high_bid = await _make_tender(
        db_session, registry_number="TEST-KEYS-SEC-PCT-01", bid_security_percent=5,
    )
    low_bid = await _make_tender(
        db_session, registry_number="TEST-KEYS-SEC-PCT-02", bid_security_percent=1,
    )
    unknown_bid = await _make_tender(
        db_session, registry_number="TEST-KEYS-SEC-PCT-03", bid_security_percent=None,
    )
    high_contract = await _make_tender(
        db_session, registry_number="TEST-KEYS-SEC-PCT-04", contract_security_percent=10,
    )
    await db_session.commit()

    bid_ids = await _run(db_session, {"bid_security_percent_min": 3})
    contract_ids = await _run(db_session, {"contract_security_percent_min": 8})
    assert str(high_bid.id) in bid_ids
    assert str(low_bid.id) not in bid_ids
    assert str(unknown_bid.id) not in bid_ids
    assert str(high_contract.id) in contract_ids


@pytest.mark.asyncio
async def test_requirements_advantages_and_delivery_address_filters(db_session):
    matching = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-DETAIL-FILTER-01",
        participant_requirements="Опыт поставки медицинского оборудования не менее трёх лет",
        advantages="Преимущество организациям инвалидов",
        delivery_address="г. Саратов, ул. Московская, 1",
    )
    other = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-DETAIL-FILTER-02",
        participant_requirements="Без дополнительных требований",
        advantages="Нет",
        delivery_address="г. Самара",
    )
    await db_session.commit()

    requirements_ids = await _run(db_session, {"participant_requirements_contains": "медицинского"})
    advantages_ids = await _run(db_session, {"advantages_contains": "инвалидов"})
    address_ids = await _run(db_session, {"delivery_address_contains": "Саратов"})
    assert str(matching.id) in requirements_ids and str(other.id) not in requirements_ids
    assert str(matching.id) in advantages_ids and str(other.id) not in advantages_ids
    assert str(matching.id) in address_ids and str(other.id) not in address_ids



@pytest.mark.asyncio
async def test_procurement_category_filter_matches_tender_and_lots(db_session):
    from app.models import TenderLot

    goods = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-CATEGORY-GOODS",
        procurement_category="goods",
    )
    mixed = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-CATEGORY-LOT",
        procurement_category=None,
    )
    other = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-CATEGORY-OTHER",
        procurement_category="service",
    )
    db_session.add(TenderLot(
        tender_id=mixed.id,
        lot_number="1",
        subject="Поставка насосов",
        procurement_category="goods",
    ))
    await db_session.commit()

    ids = await _run(db_session, {"procurement_categories": ["goods"]})
    assert str(goods.id) in ids
    assert str(mixed.id) in ids
    assert str(other.id) not in ids


@pytest.mark.asyncio
async def test_procurement_category_filter_does_not_treat_unknown_as_goods(db_session):
    unknown = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-CATEGORY-UNKNOWN",
        procurement_category=None,
    )
    await db_session.commit()

    ids = await _run(db_session, {"procurement_categories": ["goods"]})
    assert str(unknown.id) not in ids



@pytest.mark.asyncio
async def test_payment_delay_day_range_excludes_unknown_values(db_session):
    fast = await _make_tender(
        db_session, registry_number="TEST-KEYS-PAYMENT-DAYS-01", payment_after_delivery_days=15,
    )
    slow = await _make_tender(
        db_session, registry_number="TEST-KEYS-PAYMENT-DAYS-02", payment_after_delivery_days=60,
    )
    unknown = await _make_tender(
        db_session, registry_number="TEST-KEYS-PAYMENT-DAYS-03", payment_after_delivery_days=None,
    )
    await db_session.commit()

    ids = await _run(db_session, {
        "payment_after_delivery_days_min": 10,
        "payment_after_delivery_days_max": 30,
    })
    assert str(fast.id) in ids
    assert str(slow.id) not in ids
    assert str(unknown.id) not in ids



@pytest.mark.asyncio
async def test_national_regime_none_filter_requires_explicit_known_absence(db_session):
    explicit_none = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-NATIONAL-NONE",
        national_regime=[],
        national_regime_known=True,
    )
    unknown = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-NATIONAL-UNKNOWN",
        national_regime=None,
        national_regime_known=None,
    )
    prohibition = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-NATIONAL-BAN",
        national_regime=["prohibition"],
        national_regime_known=True,
    )
    await db_session.commit()

    ids = await _run(db_session, {"national_regime_none": True})
    assert str(explicit_none.id) in ids
    assert str(unknown.id) not in ids
    assert str(prohibition.id) not in ids



@pytest.mark.asyncio
async def test_sme_participation_mode_filter(db_session):
    exclusive = await _make_tender(db_session, registry_number="TEST-KEYS-SME-EXCLUSIVE", sme_participation_mode="exclusive")
    involved = await _make_tender(db_session, registry_number="TEST-KEYS-SME-INVOLVED", sme_participation_mode="required_involvement")
    unknown = await _make_tender(db_session, registry_number="TEST-KEYS-SME-UNKNOWN", sme_participation_mode=None)
    await db_session.commit()
    ids = await _run(db_session, {"sme_participation_modes": ["required_involvement"]})
    assert str(involved.id) in ids
    assert str(exclusive.id) not in ids
    assert str(unknown.id) not in ids


@pytest.mark.asyncio
async def test_procurement_direction_filter(db_session):
    equipment = await _make_tender(db_session, registry_number="TEST-KEYS-DIRECTION-EQUIPMENT", procurement_direction="equipment")
    construction = await _make_tender(db_session, registry_number="TEST-KEYS-DIRECTION-CONSTRUCTION", procurement_direction="construction")
    unknown = await _make_tender(db_session, registry_number="TEST-KEYS-DIRECTION-UNKNOWN", procurement_direction=None)
    await db_session.commit()
    ids = await _run(db_session, {"procurement_directions": ["equipment"]})
    assert str(equipment.id) in ids
    assert str(construction.id) not in ids
    assert str(unknown.id) not in ids



@pytest.mark.asyncio
async def test_participant_experience_license_and_additional_requirement_filters(db_session):
    from app.models import Tender

    experience = await _make_tender(
        db_session, registry_number="TEST-KEYS-REQ-EXPERIENCE",
        experience_required=True,
    )
    license_required = await _make_tender(
        db_session, registry_number="TEST-KEYS-REQ-LICENSE",
        license_required=True,
    )
    additional = await _make_tender(
        db_session, registry_number="TEST-KEYS-REQ-ADDITIONAL",
        additional_participant_requirements=True,
    )
    unknown = await _make_tender(
        db_session, registry_number="TEST-KEYS-REQ-UNKNOWN",
        experience_required=None, license_required=None,
        additional_participant_requirements=None,
    )
    await db_session.commit()

    experience_ids = await _run(db_session, {"experience_required": True})
    license_ids = await _run(db_session, {"license_required": True})
    additional_ids = await _run(db_session, {"additional_participant_requirements": True})
    assert str(experience.id) in experience_ids and str(unknown.id) not in experience_ids
    assert str(license_required.id) in license_ids and str(unknown.id) not in license_ids
    assert str(additional.id) in additional_ids and str(unknown.id) not in additional_ids


@pytest.mark.asyncio
async def test_multiple_source_categories_filter_plans_and_sale_tenders_without_leaking_other_laws(db_session):
    plan = await _make_tender(db_session, registry_number="TEST-KEYS-PLAN-01", law=TenderLaw.PLAN)
    sale = await _make_tender(db_session, registry_number="TEST-KEYS-SALE-01", law=TenderLaw.SALE)
    procurement = await _make_tender(db_session, registry_number="TEST-KEYS-PLAN-SALE-02", law=TenderLaw.FZ_44)
    await db_session.commit()

    ids = await _run(db_session, {"laws": [TenderLaw.PLAN.value, TenderLaw.SALE.value]})
    assert str(plan.id) in ids
    assert str(sale.id) in ids
    assert str(procurement.id) not in ids


@pytest.mark.asyncio
async def test_explicit_negative_participant_requirements_filters(db_session):
    no_experience = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-NEG-EXP-01",
        experience_required=False,
    )
    has_experience = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-NEG-EXP-02",
        experience_required=True,
    )
    unknown_experience = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-NEG-EXP-03",
        experience_required=None,
    )
    no_license = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-NEG-LIC-01",
        license_required=False,
    )
    await db_session.commit()

    ids = await _run(db_session, {"experience_required": False})
    assert str(no_experience.id) in ids
    assert str(has_experience.id) not in ids
    assert str(unknown_experience.id) not in ids

    ids = await _run(db_session, {"license_required": False})
    assert str(no_license.id) in ids


@pytest.mark.asyncio
async def test_payment_day_type_filter_distinguishes_working_and_calendar_days(db_session):
    working = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-PAY-DAYS-01",
        payment_after_delivery_days=10,
        payment_days_type="working",
    )
    calendar = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-PAY-DAYS-02",
        payment_after_delivery_days=10,
        payment_days_type="calendar",
    )
    unknown = await _make_tender(
        db_session,
        registry_number="TEST-KEYS-PAY-DAYS-03",
        payment_after_delivery_days=10,
        payment_days_type=None,
    )
    await db_session.commit()

    ids = await _run(db_session, {"payment_days_type": "working"})
    assert str(working.id) in ids
    assert str(calendar.id) not in ids
    assert str(unknown.id) not in ids
