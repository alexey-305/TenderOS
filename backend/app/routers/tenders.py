import logging
import uuid
from datetime import datetime, timedelta, timezone
from io import BytesIO

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import Text, case, cast, false, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from openpyxl import Workbook
from openpyxl.styles import Font

from app.database import get_db
from app.deps import get_optional_current_account_id
from app.models import ChangeKind, Organization, ProcedureType, Tender, TenderChange, TenderDocument, TenderFavorite, TenderLaw, TenderProtocol, TenderStatus, TenderLot
from app.schemas import TenderChangeOut, TenderExportRequest, TenderSearchExportRequest, TenderListResponse, TenderOut, TenderProtocolOut, TenderUpdate
from app.services.search_index import IndexUnavailableError, search_tenders, search_tender_ids_all
from app.services.document_matches import build_document_fragment, build_document_matches
from app.services.document_consistency import analyze_document_consistency

DOCUMENT_PREVIEW_LEN = 500

# Статусы, которые честно считаем "закрытыми" (закупка уже не принимает
# заявок) — для фильтра "Только активные"/сортировки по умолчанию. NB: это
# статус САМОЙ закупки (TenderStatus — жизненный цикл по данным источника),
# а не WorkboardStatus (личный конвейер аккаунта в сохранённых закупках) —
# их нельзя путать, см. комментарии в app/models/workspace.py.
_CLOSED_STATUSES = (TenderStatus.COMPLETED, TenderStatus.CANCELLED, TenderStatus.FAILED, TenderStatus.UNKNOWN)

logger = logging.getLogger("routers.tenders")

router = APIRouter(prefix="/api/tenders", tags=["tenders"])



EXPORT_COLUMNS = {
    "registry_number": ("Номер закупки", lambda t: t.registry_number),
    "law": ("Закон", lambda t: t.law.value if t.law else None),
    "subject": ("Предмет закупки", lambda t: t.subject or t.title),
    "description": ("Описание закупки", lambda t: t.description),
    "procurement_category": ("Категория предмета", lambda t: t.procurement_category),
    "procurement_direction": ("Направление закупки", lambda t: t.procurement_direction),
    "customer_name": ("Заказчик", lambda t: t.customer.name if t.customer else None),
    "customer_inn": ("ИНН заказчика", lambda t: t.customer.inn if t.customer else None),
    "region": ("Регион заказчика", lambda t: t.region),
    "delivery_region": ("Регион поставки", lambda t: t.delivery_region),
    "delivery_address": ("Место поставки", lambda t: t.delivery_address),
    "nmck": ("НМЦК", lambda t: float(t.nmck) if t.nmck is not None else None),
    "currency": ("Валюта", lambda t: t.currency),
    "procedure_type": ("Способ закупки", lambda t: t.procedure_type.value if t.procedure_type else None),
    "status": ("Статус закупки", lambda t: t.status.value if t.status else None),
    "submission_start_date": ("Начало подачи заявок", lambda t: _excel_datetime(t.submission_start_date, t.submission_start_date_has_time)),
    "submission_end_date": ("Окончание подачи заявок", lambda t: _excel_datetime(t.submission_end_date, t.submission_end_date_has_time)),
    "procedure_date": ("Дата процедуры", lambda t: _excel_datetime(t.procedure_date, t.procedure_date_has_time)),
    "results_date": ("Дата подведения итогов", lambda t: _excel_datetime(t.results_date, t.results_date_has_time)),
    "platform": ("Электронная площадка", lambda t: t.platform.name if t.platform else None),
    "platform_url": ("Сайт электронной площадки", lambda t: t.platform.url if t.platform else None),
    "source_url": ("Ссылка на закупку", lambda t: t.source_url),
    "documents": ("Ссылки на документы", lambda t: "\\n".join(f"{doc.file_name}: {doc.file_url}" for doc in (t.documents or []) if doc.is_current)),
    "bid_security_amount": ("Обеспечение заявки", lambda t: float(t.bid_security_amount) if t.bid_security_amount is not None else None),
    "contract_security_amount": ("Обеспечение контракта", lambda t: float(t.contract_security_amount) if t.contract_security_amount is not None else None),
    "bid_security_percent": ("Обеспечение заявки, %", lambda t: float(t.bid_security_percent) if t.bid_security_percent is not None else None),
    "contract_security_percent": ("Обеспечение контракта, %", lambda t: float(t.contract_security_percent) if t.contract_security_percent is not None else None),
    "independent_guarantee_required": ("Независимая гарантия", lambda t: "Да" if t.independent_guarantee_required is True else "Нет" if t.independent_guarantee_required is False else "Неизвестно"),
    "bid_security_form": ("Форма обеспечения заявки", lambda t: t.bid_security_form),
    "contract_security_form": ("Форма обеспечения контракта", lambda t: t.contract_security_form),
    "advance_percent": ("Аванс, %", lambda t: float(t.advance_percent) if t.advance_percent is not None else None),
    "sme_only": ("Только для СМП", lambda t: "Да" if t.sme_only is True else "Нет" if t.sme_only is False else "Неизвестно"),
    "sme_participation_mode": ("Условия участия СМП", lambda t: {"exclusive": "Только для СМП", "required_involvement": "Требуется привлечение СМП", "unrestricted": "Не ограничено участием только СМП"}.get(t.sme_participation_mode, "Не определено")),
    "national_regime": ("Национальный режим", lambda t: (", ".join(t.national_regime or []) or "Не установлен") if t.national_regime_known else "Не определено"),
    "national_regime_basis": ("Основание национального режима", lambda t: t.national_regime_basis),
    "payment_after_delivery_days": ("Срок оплаты после поставки, дней", lambda t: t.payment_after_delivery_days),
    "okpd2": ("ОКПД2", lambda t: t.okpd2),
    "participant_requirements": ("Требования к участникам", lambda t: t.participant_requirements),
    "experience_required": ("Требуется опыт", lambda t: "Да" if t.experience_required is True else "Нет" if t.experience_required is False else "Не определено"),
    "license_required": ("Требуется лицензия/допуск", lambda t: "Да" if t.license_required is True else "Нет" if t.license_required is False else "Не определено"),
    "additional_participant_requirements": ("Дополнительные требования к участнику", lambda t: "Да" if t.additional_participant_requirements is True else "Нет" if t.additional_participant_requirements is False else "Не определено"),
    "advantages": ("Преимущества", lambda t: t.advantages),
    "payment_terms": ("Условия оплаты", lambda t: t.payment_terms),
    "winner": ("Победитель", lambda t: t.winner_organization.name if t.winner_organization else None),
    "final_price": ("Цена контракта", lambda t: float(t.final_price) if t.final_price is not None else None),
    "participants_count": ("Количество участников", lambda t: t.participants_count),
    "lots_count": ("Количество лотов", lambda t: len(t.lots or [])),
}


def _excel_datetime(value, has_time: bool = True):
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone(timedelta(hours=3))).replace(tzinfo=None)
    return value if has_time else value.date()


async def _build_tenders_xlsx(ids: list[uuid.UUID], columns: list[str], db: AsyncSession):
    if not ids:
        raise HTTPException(status_code=400, detail="Передайте хотя бы один id закупки")
    if len(ids) > 10000:
        raise HTTPException(status_code=413, detail="За один экспорт можно выгрузить не более 100 000 закупок")
    selected_columns = columns or list(EXPORT_COLUMNS)
    unknown = sorted(set(selected_columns) - set(EXPORT_COLUMNS))
    if unknown:
        raise HTTPException(status_code=422, detail=f"Неизвестные столбцы: {', '.join(unknown)}")

    stmt = (
        select(Tender)
        .where(Tender.id.in_(ids))
        .options(
            selectinload(Tender.customer),
            selectinload(Tender.platform),
            selectinload(Tender.winner_organization),
            selectinload(Tender.lots),
            selectinload(Tender.documents),
        )
    )
    rows = (await db.execute(stmt)).scalars().all()
    by_id = {row.id: row for row in rows}
    ordered = [by_id[tender_id] for tender_id in ids if tender_id in by_id]

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Закупки"
    sheet.append([EXPORT_COLUMNS[key][0] for key in selected_columns])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for tender in ordered:
        sheet.append([EXPORT_COLUMNS[key][1](tender) for key in selected_columns])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column_cells in sheet.columns:
        letter = column_cells[0].column_letter
        width = min(max(max(len(str(cell.value or "")) for cell in column_cells) + 2, 12), 60)
        sheet.column_dimensions[letter].width = width

    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="tenderos-export.xlsx"'},
    )


@router.get("/export.xlsx")
async def export_tenders_xlsx(
    ids: list[uuid.UUID] = Query(default=[], max_length=500),
    columns: list[str] = Query(default=[]),
    db: AsyncSession = Depends(get_db),
):
    """Совместимость со старым GET API экспорта (не более 500 id)."""
    return await _build_tenders_xlsx(ids, columns, db)


@router.post("/export.xlsx")
async def export_tenders_xlsx_post(
    payload: TenderExportRequest,
    db: AsyncSession = Depends(get_db),
):
    """Экспорт выбранных или всех найденных закупок в XLSX без длинного URL."""
    return await _build_tenders_xlsx(payload.ids, payload.columns, db)


@router.post("/export-search.xlsx")
async def export_search_results_xlsx(
    payload: TenderSearchExportRequest,
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID | None = Depends(get_optional_current_account_id),
):
    """Экспорт всей выборки по фильтрам, включая результаты OpenSearch за пределами первой страницы."""
    filters = payload.filters or {}
    q = str(filters.get("q") or "").strip() or None
    law_value = filters.get("law")
    status_value = filters.get("status")
    procedure_value = filters.get("procedure_type")
    region = str(filters.get("region") or "").strip() or None
    customer = str(filters.get("customer") or "").strip() or None
    okpd2 = str(filters.get("okpd2") or "").strip() or None
    is_favorite = filters.get("is_favorite")
    active_only = bool(filters.get("active_only"))
    now = datetime.now(timezone.utc)

    try:
        law = TenderLaw(law_value) if law_value else None
        status = TenderStatus(status_value) if status_value else None
        procedure_type = ProcedureType(procedure_value) if procedure_value else None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Недопустимое значение фильтра: {exc}") from exc

    open_search_ids: list[str] | None = None
    if q:
        try:
            open_search_ids, total_hits, truncated = await search_tender_ids_all(
                q=q, law=law.value if law else None, region=region, max_results=100_000,
            )
            if truncated:
                raise HTTPException(
                    status_code=413,
                    detail=f"По запросу найдено {total_hits} закупок; текущий предел одного XLSX-экспорта — 100 000.",
                )
        except IndexUnavailableError as exc:
            logger.warning("OpenSearch недоступен при экспорте всей выборки; используется PostgreSQL: %s", exc)

    stmt = select(Tender.id)
    if open_search_ids is not None:
        stmt = stmt.where(Tender.id.in_([uuid.UUID(value) for value in open_search_ids]) if open_search_ids else false())
    elif q:
        document_match = select(TenderDocument.tender_id).where(
            TenderDocument.is_indexed.is_(True),
            TenderDocument.is_current.is_(True),
            TenderDocument.extracted_text.ilike(f"%{q}%"),
        )
        customer_match = select(Organization.id).where(Organization.name.ilike(f"%{q}%"))
        pattern = f"%{q}%"
        stmt = stmt.where(or_(
            Tender.title.ilike(pattern),
            Tender.subject.ilike(pattern),
            Tender.description.ilike(pattern),
            Tender.id.in_(document_match),
            Tender.customer_id.in_(customer_match),
        ))

    if law:
        stmt = stmt.where(Tender.law == law)
    if status:
        stmt = stmt.where(Tender.status == status)
    if region:
        stmt = stmt.where(Tender.region == region)
    if filters.get("min_nmck") not in (None, ""):
        stmt = stmt.where(Tender.nmck >= float(filters["min_nmck"]))
    if filters.get("max_nmck") not in (None, ""):
        stmt = stmt.where(Tender.nmck <= float(filters["max_nmck"]))
    if procedure_type:
        stmt = stmt.where(Tender.procedure_type == procedure_type)
    if customer:
        if customer.isdigit() and len(customer) in (10, 12):
            customer_match = select(Organization.id).where(Organization.inn == customer)
        else:
            customer_match = select(Organization.id).where(Organization.name.ilike(f"%{customer}%"))
        stmt = stmt.where(Tender.customer_id.in_(customer_match))
    if okpd2:
        lot_items_text = cast(TenderLot.items, Text)
        lot_match = select(TenderLot.tender_id).where(or_(
            TenderLot.okpd2.ilike(f"{okpd2}%"),
            lot_items_text.ilike(f'%"okpd2"%"{okpd2}%'),
        ))
        stmt = stmt.where(or_(Tender.okpd2.ilike(f"{okpd2}%"), Tender.id.in_(lot_match)))
    if is_favorite is not None:
        if account_id is None:
            stmt = stmt.where(false() if bool(is_favorite) else true())
        else:
            favorite_ids = select(TenderFavorite.tender_id).where(TenderFavorite.account_id == account_id)
            condition = Tender.id.in_(favorite_ids)
            stmt = stmt.where(condition if bool(is_favorite) else ~condition)
    if active_only:
        stmt = stmt.where(
            Tender.status.not_in(_CLOSED_STATUSES)
            & (Tender.submission_end_date.is_(None) | (Tender.submission_end_date >= now))
        )

    id_result = await db.execute(stmt.order_by(Tender.submission_end_date.asc().nulls_last(), Tender.id))
    ids = list(id_result.scalars().all())
    if not ids:
        raise HTTPException(status_code=404, detail="По заданным фильтрам закупки не найдены")
    if len(ids) > 100_000:
        raise HTTPException(status_code=413, detail="За один экспорт можно выгрузить не более 100 000 закупок")
    return await _build_tenders_xlsx(ids, payload.columns, db)


@router.get("", response_model=TenderListResponse)
async def list_tenders(
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID | None = Depends(get_optional_current_account_id),
    q: str | None = Query(default=None, description="Поиск по названию/предмету/заказчику"),
    law: TenderLaw | None = None,
    status: TenderStatus | None = None,
    region: str | None = None,
    min_nmck: float | None = None,
    max_nmck: float | None = None,
    is_favorite: bool | None = Query(default=None, description="Только избранные закупки"),
    okpd2: str | None = Query(
        default=None,
        description="Фильтр по коду ОКПД2 — префикс группы (например '26' или '26.20'), не точное совпадение",
    ),
    procedure_type: ProcedureType | None = Query(default=None, description="Способ определения поставщика"),
    customer: str | None = Query(
        default=None,
        description=(
            "Фильтр по заказчику — ИНН (точное совпадение, 10 или 12 цифр) или часть названия "
            "(поиск без учёта регистра)"
        ),
    ),
    active_only: bool | None = Query(
        default=None,
        description=(
            "Только активные закупки — подача заявок ещё не закрыта и срок не истёк "
            "(исключает completed/cancelled/failed и submission_end_date в прошлом)"
        ),
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
):
    search_engine = "postgres"
    opensearch_ids: list[str] | None = None
    document_snippets: dict[str, str] = {}
    search_result: dict | None = None

    if q:
        # Полнотекстовый поиск — через OpenSearch (морфология, релевантность).
        # Если кластер недоступен, честно откатываемся на ILIKE по Postgres —
        # и говорим об этом в ответе (search_engine), а не маскируем откат.
        try:
            search_result = await search_tenders(
                q=q, law=law.value if law else None, region=region, page=page, page_size=page_size
            )
            opensearch_ids = search_result["ids"]
            document_snippets = search_result.get("document_snippets", {})
            search_engine = "opensearch"
        except IndexUnavailableError as exc:
            logger.warning("OpenSearch недоступен, откат на ILIKE по Postgres: %s", exc)

    stmt = select(Tender).options(
        selectinload(Tender.customer),
        selectinload(Tender.platform),
        selectinload(Tender.lots),
        selectinload(Tender.winner_organization),
    )
    count_stmt = select(func.count()).select_from(Tender)

    if opensearch_ids is not None:
        ids = [uuid.UUID(i) for i in opensearch_ids] or [uuid.uuid4()]  # пустой список -> заведомо пустая выборка
        stmt = stmt.where(Tender.id.in_(ids))
        count_stmt = count_stmt.where(Tender.id.in_(ids))
    elif q:
        # Честный упрощённый fallback: ILIKE без морфологии и ранжирования,
        # но поиск должен охватывать основные текстовые поля закупки и
        # текущие обработанные вложения, а не только subject.
        document_match = select(TenderDocument.tender_id).where(
            TenderDocument.is_indexed.is_(True),
            TenderDocument.is_current.is_(True),
            TenderDocument.extracted_text.ilike(f"%{q}%"),
        )
        customer_match = select(Organization.id).where(Organization.name.ilike(f"%{q}%"))
        pattern = f"%{q}%"
        condition = or_(
            Tender.title.ilike(pattern),
            Tender.subject.ilike(pattern),
            Tender.description.ilike(pattern),
            Tender.id.in_(document_match),
            Tender.customer_id.in_(customer_match),
        )
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    if law:
        stmt = stmt.where(Tender.law == law)
        count_stmt = count_stmt.where(Tender.law == law)
    if status:
        stmt = stmt.where(Tender.status == status)
        count_stmt = count_stmt.where(Tender.status == status)
    if region:
        stmt = stmt.where(Tender.region == region)
        count_stmt = count_stmt.where(Tender.region == region)
    if min_nmck is not None:
        stmt = stmt.where(Tender.nmck >= min_nmck)
        count_stmt = count_stmt.where(Tender.nmck >= min_nmck)
    if max_nmck is not None:
        stmt = stmt.where(Tender.nmck <= max_nmck)
        count_stmt = count_stmt.where(Tender.nmck <= max_nmck)
    if is_favorite is not None:
        if account_id is None:
            favorite_condition = False if is_favorite else True
            stmt = stmt.where(favorite_condition)
            count_stmt = count_stmt.where(favorite_condition)
        else:
            favorite_ids = select(TenderFavorite.tender_id).where(TenderFavorite.account_id == account_id)
            favorite_condition = Tender.id.in_(favorite_ids)
            if not is_favorite:
                favorite_condition = ~favorite_condition
            stmt = stmt.where(favorite_condition)
            count_stmt = count_stmt.where(favorite_condition)
    if okpd2:
        # Префиксное совпадение по ОКПД2 в карточке, лоте и каждой вложенной
        # позиции lotItems (223-ФЗ). Иначе фильтр теряет все позиции, кроме
        # первой, которую старые поля Tender/TenderLot могли представить.
        lot_items_text = cast(TenderLot.items, Text)
        lot_match = select(TenderLot.tender_id).where(
            or_(
                TenderLot.okpd2.ilike(f"{okpd2}%"),
                lot_items_text.ilike(f'%"okpd2"%"{okpd2}%'),
            )
        )
        okpd2_condition = or_(Tender.okpd2.ilike(f"{okpd2}%"), Tender.id.in_(lot_match))
        stmt = stmt.where(okpd2_condition)
        count_stmt = count_stmt.where(okpd2_condition)
    if procedure_type:
        stmt = stmt.where(Tender.procedure_type == procedure_type)
        count_stmt = count_stmt.where(Tender.procedure_type == procedure_type)
    if customer:
        # ИНН вводится как точное число (10 цифр — юрлицо, 12 — ИП); иначе —
        # поиск по части названия без учёта регистра. EXISTS через IN по id,
        # а не JOIN — чтобы не плодить дубликаты строк тендера, тот же приём,
        # что уже используется для document_match выше.
        stripped = customer.strip()
        if stripped.isdigit() and len(stripped) in (10, 12):
            customer_match = select(Organization.id).where(Organization.inn == stripped)
        else:
            customer_match = select(Organization.id).where(Organization.name.ilike(f"%{customer}%"))
        customer_condition = Tender.customer_id.in_(customer_match)
        stmt = stmt.where(customer_condition)
        count_stmt = count_stmt.where(customer_condition)

    now = datetime.now(timezone.utc)
    # Реальный найденный баг (2026-12-02): раньше список по умолчанию
    # сортировался строго по submission_end_date ASC без учёта того, что эта
    # дата уже прошла — а значит давно просроченные/отменённые закупки
    # (возможно, годовой давности) оказывались НА ПЕРВОЙ СТРАНИЦЕ, выше
    # реально активных и только что загруженных (включая новые 223-ФЗ).
    # Внешне это выглядело как "все закупки старые", хотя новые данные в базе
    # были — просто не попадали на первую страницу при сортировке по
    # умолчанию. Теперь: действительно активные (дедлайн не прошёл и статус
    # не закрыт) сортируются перед просроченными/закрытыми, а не вперемешку.
    is_closed_or_expired = case(
        (Tender.status.in_(_CLOSED_STATUSES), 1),
        (Tender.submission_end_date.is_not(None) & (Tender.submission_end_date < now), 1),
        else_=0,
    )
    if active_only:
        active_condition = Tender.status.not_in(_CLOSED_STATUSES) & (
            Tender.submission_end_date.is_(None) | (Tender.submission_end_date >= now)
        )
        stmt = stmt.where(active_condition)
        count_stmt = count_stmt.where(active_condition)

    search_limit_reached = bool(search_result and search_result.get("limit_reached"))
    if opensearch_ids is not None:
        # OpenSearch задаёт порядок релевантности, но все структурные фильтры
        # применяются в PostgreSQL. Считаем уже отфильтрованную выборку и только
        # после этого делаем offset/limit, иначе страницы были неполными.
        total = (await db.execute(count_stmt)).scalar_one()
        if opensearch_ids:
            ranked_ids = [uuid.UUID(value) for value in opensearch_ids]
            relevance_order = case(
                {tender_id: position for position, tender_id in enumerate(ranked_ids)},
                value=Tender.id,
            )
            stmt = stmt.order_by(relevance_order)
        else:
            stmt = stmt.order_by(Tender.id)
        stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        result = await db.execute(stmt)
        items = result.scalars().all()
    else:
        total = (await db.execute(count_stmt)).scalar_one()
        stmt = stmt.order_by(is_closed_or_expired.asc(), Tender.submission_end_date.asc().nulls_last())
        stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        result = await db.execute(stmt)
        items = result.scalars().all()

    document_matches = await build_document_matches(db, [item.id for item in items], [q] if q else [])
    favorite_ids_set: set[uuid.UUID] = set()
    if account_id and items:
        favorite_result = await db.execute(
            select(TenderFavorite.tender_id).where(
                TenderFavorite.account_id == account_id,
                TenderFavorite.tender_id.in_([item.id for item in items]),
            )
        )
        favorite_ids_set = set(favorite_result.scalars().all())
    response_items = [
        TenderOut.model_validate(item).model_copy(update={"is_favorite": item.id in favorite_ids_set})
        for item in items
    ]

    return TenderListResponse(
        items=response_items,
        total=total,
        page=page,
        page_size=page_size,
        search_engine=search_engine,
        search_limit_reached=search_limit_reached,
        document_snippets=document_snippets,
        document_matches=document_matches,
    )


@router.get("/{tender_id}/changes", response_model=list[TenderChangeOut])
async def list_tender_changes(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """История существенных изменений закупки (без технической записи о создании)."""
    result = await db.execute(
        select(TenderChange)
        .where(
            TenderChange.tender_id == tender_id,
            TenderChange.kind != ChangeKind.CREATED,
        )
        .order_by(TenderChange.detected_at.desc())
        .limit(100)
    )
    return result.scalars().all()


@router.get("/{tender_id}", response_model=TenderOut)
async def get_tender(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID | None = Depends(get_optional_current_account_id),
):
    stmt = select(Tender).where(Tender.id == tender_id).options(
        selectinload(Tender.customer),
        selectinload(Tender.platform),
        selectinload(Tender.lots),
        selectinload(Tender.winner_organization),
    )
    result = await db.execute(stmt)
    tender = result.scalar_one_or_none()
    if tender is None:
        raise HTTPException(status_code=404, detail="Тендер не найден")
    is_favorite = False
    if account_id:
        favorite = await db.execute(
            select(TenderFavorite.id).where(
                TenderFavorite.account_id == account_id, TenderFavorite.tender_id == tender_id
            )
        )
        is_favorite = favorite.scalar_one_or_none() is not None
    return TenderOut.model_validate(tender).model_copy(update={"is_favorite": is_favorite})


@router.patch("/{tender_id}", response_model=TenderOut)
async def update_tender(
    tender_id: uuid.UUID,
    payload: TenderUpdate,
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID | None = Depends(get_optional_current_account_id),
):
    stmt = select(Tender).where(Tender.id == tender_id).options(
        selectinload(Tender.customer),
        selectinload(Tender.platform),
        selectinload(Tender.lots),
        selectinload(Tender.winner_organization),
    )
    result = await db.execute(stmt)
    tender = result.scalar_one_or_none()
    if tender is None:
        raise HTTPException(status_code=404, detail="Тендер не найден")

    if payload.status is not None:
        tender.status = payload.status
    if payload.is_favorite is not None:
        if account_id is None:
            raise HTTPException(status_code=401, detail="Для управления избранным требуется авторизация")
        favorite_result = await db.execute(
            select(TenderFavorite).where(
                TenderFavorite.account_id == account_id, TenderFavorite.tender_id == tender_id
            )
        )
        favorite = favorite_result.scalar_one_or_none()
        if payload.is_favorite and favorite is None:
            db.add(TenderFavorite(account_id=account_id, tender_id=tender_id))
        elif not payload.is_favorite and favorite is not None:
            await db.delete(favorite)

    await db.commit()
    await db.refresh(tender)
    is_favorite = False
    if account_id:
        favorite_result = await db.execute(
            select(TenderFavorite.id).where(
                TenderFavorite.account_id == account_id, TenderFavorite.tender_id == tender_id
            )
        )
        is_favorite = favorite_result.scalar_one_or_none() is not None
    return TenderOut.model_validate(tender).model_copy(update={"is_favorite": is_favorite})


@router.get("/{tender_id}/documents", response_model=list[dict])
async def list_tender_documents(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """
    Вложения закупки (п.7 ТЗ). file_url/document_type реально заполняются
    коннектором ЕИС из attachmentsInfo извещения (app/connectors/eis.py);
    extracted_text/is_indexed — Celery-задачей process_pending_documents_task
    (app/services/document_processing.py), которая скачивает файл и
    прогоняет через pdfplumber/Tesseract/python-docx/openpyxl/xlrd
    (app/services/document_text.py). is_indexed=False честно значит
    "ещё не обработан", а не "текста нет".
    """
    tender = await db.get(Tender, tender_id)
    if tender is None:
        raise HTTPException(status_code=404, detail="Тендер не найден")

    documents = (
        (await db.execute(select(TenderDocument)
            .where(TenderDocument.tender_id == tender_id)
            .order_by(TenderDocument.file_name, TenderDocument.version_number.desc())))
        .scalars()
        .all()
    )
    return [
        {
            "id": doc.id,
            "file_name": doc.file_name,
            "file_url": doc.file_url,
            "document_type": doc.document_type,
            "is_indexed": doc.is_indexed,
            "extracted_text_preview": (
                (doc.extracted_text[:DOCUMENT_PREVIEW_LEN] + "…")
                if doc.extracted_text and len(doc.extracted_text) > DOCUMENT_PREVIEW_LEN
                else doc.extracted_text
            ),
            "uploaded_at": doc.uploaded_at,
            "version_number": doc.version_number or 1,
            "previous_version_id": doc.previous_version_id,
            "is_current": doc.is_current,
            "content_sha256": doc.content_sha256,
            "source_file_size": doc.source_file_size,
            "source_document_date": doc.source_document_date,
            "source_description": doc.source_description,
            "conditions_evidence": doc.conditions_evidence or {},
            "processing_error": doc.processing_error,
            "needs_reprocessing": doc.needs_reprocessing,
        }
        for doc in documents
    ]


@router.get("/{tender_id}/documents/{document_id}/fragment", response_model=dict)
async def get_tender_document_fragment(
    tender_id: uuid.UUID,
    document_id: uuid.UUID,
    offset: int = Query(ge=0),
    length: int = Query(default=1, ge=0, le=500),
    db: AsyncSession = Depends(get_db),
):
    """Точный текстовый фрагмент документа вокруг найденного совпадения."""
    document = await db.get(TenderDocument, document_id)
    if document is None or document.tender_id != tender_id:
        raise HTTPException(status_code=404, detail="Документ закупки не найден")
    if not document.is_indexed or not document.extracted_text:
        raise HTTPException(status_code=409, detail="Текст документа ещё не обработан")
    try:
        fragment = build_document_fragment(document.extracted_text, offset, length)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "document_id": document.id,
        "file_name": document.file_name,
        "file_url": document.file_url,
        **fragment,
    }


@router.get("/{tender_id}/consistency", response_model=list[dict])
async def get_tender_document_consistency(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """Evidence-backed contradictions between current procurement documents."""
    tender = await db.get(Tender, tender_id)
    if tender is None:
        raise HTTPException(status_code=404, detail="Тендер не найден")
    documents = (
        (await db.execute(select(TenderDocument).where(
            TenderDocument.tender_id == tender_id,
            TenderDocument.is_current.is_(True),
            TenderDocument.is_indexed.is_(True),
        ))).scalars().all()
    )
    return analyze_document_consistency([{
        "file_name": doc.file_name,
        "document_type": doc.document_type,
        "source_description": doc.source_description,
        "is_current": doc.is_current,
        "extracted_text": doc.extracted_text,
    } for doc in documents])


@router.get("/{tender_id}/protocols", response_model=list[TenderProtocolOut])
async def list_tender_protocols(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """
    Протоколы закупки 44-ФЗ и 223-ФЗ, включая заявки, лоты, приложения
    и события отмены. Данные 223-ФЗ сохраняют исходные коды/названия типов
    и полный разобранный payload без криптографических подписей.
    """
    tender = await db.get(Tender, tender_id)
    if tender is None:
        raise HTTPException(status_code=404, detail="Тендер не найден")

    result = await db.execute(
        select(TenderProtocol)
        .where(TenderProtocol.tender_id == tender_id)
        .order_by(TenderProtocol.published_at.desc().nullslast())
    )
    return result.scalars().all()
