"""
Адаптер ЕИС для 223-ФЗ. Извещения и протоколы используют один интеграционный
сервис getDocsByOrgRegion/getDocsIP и общий GOST-TLS транспорт с 44-ФЗ, но
различаются documentType223 и XML-схемами.

1. Для извещений используется subsystemType=RI223 и отдельный набор
   documentType223 из settings.eis_document_types_223. Для каждого типа
   выполняется отдельный запрос, архивы объединяются.
2. XML извещения имеет корень purchaseNotice и разбирается
   _parse_223_notification_xml. Даты, регион, заказчик, ЭТП, позиции и
   структурированные поля не копируются из схемы 44-ФЗ.
3. Для протоколов используется самостоятельный набор актуальных публичных
   documentType223 из nsiDocumentTypes223, хранящийся в
   settings.eis_document_types_223_protocols.
4. fetch_protocols поддерживает purchaseProtocol, purchaseProtocolPAEP,
   protocolCancellation и protocolLotAllocation. Для lotAllocation используется
   общий разбор фактического Data-блока без предположения о схеме
   purchaseProtocol. Протоколы разбираются _parse_223_protocol_xml;
   неизвестные поля сохраняются в raw_data,
   криптографические подписи исключаются, приложения сохраняются отдельно.
5. type/typeName внутри XML — код и название формы протокола, а не
   documentType223 из справочника ЕИС. Они сохраняются раздельно.
6. Протоколы, заявки, лоты, сведения о поставщиках, результаты рассмотрения
   и ссылки на приложения передаются в общий сервис apply_protocol.
   PAEP и отмены хранятся как отдельные события/форматы и не перезаписывают
   итоговую цену закупки.
7. Полный XML-набор для проверки парсера собран из публичных документов ЕИС
   (260 purchaseProtocol, 35 purchaseProtocolPAEP и 5 protocolCancellation).
"""

from __future__ import annotations

import io
import logging
import re
import uuid
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

from app.config import get_settings
from app.connectors.base import (
    BaseConnector,
    ConnectorError,
    ConnectorUnavailableError,
    RawTenderCard,
    RawTenderRef,
)
from app.connectors.eis import _child, _local, _text, _descendant_text, _parse_date_with_time_flag, _classify_procurement_category, _classify_procurement_direction  # честно переиспользуем, не дублируем
from app.models.enums import ProcedureType, TenderLaw, TenderStatus
from app.services.eis_client import EisClient, EisClientError

logger = logging.getLogger("connectors.eis223")

# Подтверждён только код 'P' (реальный образец, 2026-12-01). Остальные
# значения этого однобуквенного поля пока не подтверждены XSD/справочником.
# Не приписываем неизвестной закупке статус PUBLISHED: сохраняем UNKNOWN,
# логируем исходный код и ждём подтверждённого mapping.
_STATUS_MAP: dict[str, TenderStatus] = {
    "P": TenderStatus.PUBLISHED,
}

_PROCEDURE_TYPE_KEYWORDS = [
    ("единственного поставщика", ProcedureType.SINGLE_SUPPLIER),
    ("аукцион", ProcedureType.ELECTRONIC_AUCTION),
    ("конкурс", ProcedureType.OPEN_TENDER),
    ("запрос котировок", ProcedureType.REQUEST_FOR_QUOTATIONS),
    ("запрос предложений", ProcedureType.REQUEST_FOR_PROPOSALS),
]


def _guess_procedure_type(purchase_code_name: str | None) -> ProcedureType:
    """
    Сопоставление по тексту purchaseCodeName (человекочитаемое официальное
    название способа закупки из реального ответа), а не по числовому
    purchaseMethodCode — таблицы соответствия кодов 223-ФЗ нет под рукой,
    а текст названия способа закупки однозначен и реален.
    """
    if not purchase_code_name:
        return ProcedureType.OTHER
    lowered = purchase_code_name.lower()
    for keyword, procedure_type in _PROCEDURE_TYPE_KEYWORDS:
        if keyword in lowered:
            return procedure_type
    return ProcedureType.OTHER


def _build_get_docs_by_org_region_envelope_223(
    *, token: str, region: str, subsystem_type: str, document_type223: str, exact_date: str
) -> str:
    request_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:ws="http://zakupki.gov.ru/fz44/get-docs-ip/ws">
  <soapenv:Header>
    <individualPerson_token>{token}</individualPerson_token>
  </soapenv:Header>
  <soapenv:Body>
    <ws:getDocsByOrgRegionRequest>
      <index>
        <id>{request_id}</id>
        <createDateTime>{created_at}</createDateTime>
        <mode>PROD</mode>
      </index>
      <selectionParams>
        <orgRegion>{region}</orgRegion>
        <subsystemType>{subsystem_type}</subsystemType>
        <documentType223>{document_type223}</documentType223>
        <periodInfo>
          <exactDate>{exact_date}</exactDate>
        </periodInfo>
      </selectionParams>
    </ws:getDocsByOrgRegionRequest>
  </soapenv:Body>
</soapenv:Envelope>"""


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _parse_float(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _parse_bool(value: str | None) -> bool | None:
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized in {"true", "1", "yes"}:
        return True
    if normalized in {"false", "0", "no"}:
        return False
    return None


def _parse_223_notification_xml(raw: bytes) -> RawTenderCard:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ConnectorError(f"Не удалось разобрать XML извещения 223-ФЗ: {exc}") from exc

    # <ns2:purchaseNotice>/body/item/purchaseNoticeData — namespace-префикс у
    # body/item/purchaseNoticeData в реальном образце отсутствует (эти теги
    # объявлены в default-namespace http://zakupki.gov.ru/223fz/types/1,
    # только корневой элемент и некоторые вложенные — в ns2), поэтому ищем по
    # локальным именам тегов (_local), как и везде в проекте для EIS XML.
    body = _child(root, "body")
    item = _child(body, "item")
    data = _child(item, "purchaseNoticeData")
    if data is None:
        raise ConnectorError("В извещении 223-ФЗ не найден purchaseNoticeData")

    registration_number = _text(_child(data, "registrationNumber"))
    name = _text(_child(data, "name"))
    url_eis = _text(_child(data, "urlEIS"))
    # В реальном извещении 223-ФЗ urlVSRZ ведёт непосредственно на карточку
    # закупки на ЭТП. urlEIS ведёт в приватный раздел личного кабинета ЕИС.
    # Для перехода пользователя приоритетна карточка ЭТП; ссылка ЕИС остаётся
    # в raw_payload как href_eis для диагностики и fallback.
    url_vsrz = _text(_child(data, "urlVSRZ"))

    customer_elem = _child(data, "customer", "mainInfo")
    customer = None
    region = None
    if customer_elem is not None:
        region = _text(_child(customer_elem, "region"))
        customer = {
            "inn": _text(_child(customer_elem, "inn")),
            "kpp": _text(_child(customer_elem, "kpp")),
            "name": _text(_child(customer_elem, "shortName")) or _text(_child(customer_elem, "fullName")),
            "full_name": _text(_child(customer_elem, "fullName")),
            "region": region,
        }

    purchase_code_name = _text(_child(data, "purchaseCodeName"))
    procedure_type = _guess_procedure_type(purchase_code_name)

    status_code = _text(_child(data, "status"))
    cancelled_values = [
        _parse_bool(_text(node))
        for node in data.iter()
        if _local(node.tag) == "cancelled"
    ]
    cancelled = (
        True if cancelled_values and all(value is True for value in cancelled_values)
        else False if cancelled_values and all(value is False for value in cancelled_values)
        else None
    )
    if cancelled is True:
        status = TenderStatus.CANCELLED
    elif status_code and status_code not in _STATUS_MAP:
        logger.warning(
            "[eis223] неизвестный код статуса извещения %s: %r — сохраняем UNKNOWN, не предполагаем PUBLISHED",
            registration_number,
            status_code,
        )
    if cancelled is not True:
        status = _STATUS_MAP.get(status_code or "", TenderStatus.UNKNOWN)

    # Сырые ISO-строки, НЕ разобранные date/datetime объекты — card.data
    # целиком уходит в TenderOrigin.raw_payload (JSON-колонка), а date/
    # datetime не JSON-сериализуемы (реальная ошибка, найдена при живой
    # проверке через dedup.upsert_tender_from_card 2026-12-01). Разбор в
    # date/datetime происходит только в extract_tender_defaults — тот же
    # приём, что и в eis.py (там card.data хранит *_raw строки, а не объекты).
    publish_date_raw = _text(_child(data, "publicationDateTime"))
    submission_end_date_raw = _text(_child(data, "submissionCloseDateTime"))
    # summingupDateTime — дата подведения итогов, а не дата торгов.
    results_date_raw = _text(_child(data, "placingProcedure", "summingupDateTime"))
    # В части редакций/форм извещения дата процедуры может передаваться отдельно.
    # Не выводим её из даты окончания подачи заявок: для 223-ФЗ нет общего
    # правила "+2 часа", действующего для электронного аукциона по 44-ФЗ.
    procedure_date_raw = (
        _text(_child(data, "procedureDate"))
        or _text(_child(data, "placingProcedure", "procedureDate"))
        or _text(_child(data, "placingProcedure", "procedureDateTime"))
    )

    platform_elem = _child(data, "electronicPlaceInfo")
    platform_name = _text(_child(platform_elem, "name")) if platform_elem is not None else None
    platform_url = _text(_child(platform_elem, "url")) if platform_elem is not None else None

    # ns2:contact — прямой потомок purchaseNoticeData (подтверждено реальным
    # образцом), НЕ вложен внутрь placer/customer, несмотря на то что по
    # смыслу относится к заказчику/организатору.
    contact_elem = _child(data, "contact")
    contact_person = None
    contact_phone = None
    contact_email = None
    if contact_elem is not None:
        last_name = _text(_child(contact_elem, "lastName"))
        first_name = _text(_child(contact_elem, "firstName"))
        middle_name = _text(_child(contact_elem, "middleName"))
        contact_person = " ".join(p for p in (last_name, first_name, middle_name) if p) or None
        contact_phone = _text(_child(contact_elem, "phone"))
        contact_email = _text(_child(contact_elem, "email"))

    # applSubmisionStartDate — прямой потомок purchaseNoticeData, только дата
    # (без времени), подтверждено реальным образцом. datetime.fromisoformat
    # принимает чистую дату как полночь, тем же способом уже разбираются
    # дата-без-времени поля в eis.py (_parse_dt единый на оба коннектора).
    submission_start_date_raw = _text(_child(data, "applSubmisionStartDate"))

    # Документы вложений — attachments/document (не attachmentsInfo, как у
    # 44-ФЗ) — тот же целевой shape {url, file_name, doc_kind_name}, который
    # ожидает app.services.dedup._sync_documents.
    documents: list[dict] = []
    attachments = _child(data, "attachments")
    if attachments is not None:
        for document in attachments:
            if _local(document.tag) != "document":
                continue
            url = _text(_child(document, "url"))
            file_name = _text(_child(document, "fileName"))
            if not url or not file_name:
                continue
            file_size_raw = _text(_child(document, "fileSize"))
            documents.append({
                "url": url,
                "file_name": file_name,
                "doc_kind_name": None,
                "file_size": int(file_size_raw) if file_size_raw and file_size_raw.isdigit() else None,
                "doc_date": _text(_child(document, "docDate")),
                "doc_description": _text(_child(document, "docDescription")),
            })

    # Лоты — lots/lot/lotData. isLotOriented=false в образце, но структура
    # всё равно list[lot], поэтому единообразно обходим список (один элемент
    # для не-лотовых закупок, несколько — для лотовых).
    lots: list[dict] = []
    nmck_total = 0.0
    nmck_found = False
    currency_code = "RUB"
    okpd2_first = None
    region_delivery = None
    delivery_region = None
    sme_flags: list[bool] = []
    sme_involvement_flags: list[bool] = []
    national_regime: set[str] = set()
    national_regime_seen = False
    lots_elem = _child(data, "lots")
    if lots_elem is not None:
        for lot_idx, lot in enumerate([c for c in lots_elem if _local(c.tag) == "lot"], start=1):
            lot_data = _child(lot, "lotData")
            if lot_data is None:
                continue
            ordinal = _text(_child(lot, "ordinalNumber")) or str(lot_idx)
            subject = _text(_child(lot_data, "subject")) or name or ""
            initial_sum = _parse_float(_text(_child(lot_data, "initialSum")))
            if initial_sum is not None:
                nmck_total += initial_sum
                nmck_found = True
            currency_code = _text(_child(lot_data, "currency", "code")) or currency_code
            delivery_place = _child(lot_data, "deliveryPlace")
            if delivery_place is not None:
                if region_delivery is None:
                    region_delivery = _text(_child(delivery_place, "address"))
                if delivery_region is None:
                    raw_region = _text(_child(delivery_place, "region"))
                    delivery_region = " ".join(raw_region.split()) if raw_region else None
            sme_flag = _parse_bool(_text(_child(lot_data, "forSmallOrMiddle")))
            if sme_flag is not None:
                sme_flags.append(sme_flag)
            subcontractors_flag = _parse_bool(_text(_child(lot_data, "subcontractorsRequirement")))
            if subcontractors_flag is not None:
                sme_involvement_flags.append(subcontractors_flag)
            subcontractors_flag = _parse_bool(_text(_child(lot_data, "subcontractorsRequirement")))
            if subcontractors_flag is not None:
                sme_involvement_flags.append(subcontractors_flag)
            superiority_flag = _parse_bool(_text(_child(lot_data, "superiorityNationalRegime")))
            if superiority_flag is not None:
                national_regime_seen = True
            if superiority_flag is True:
                national_regime.add("preference")
            
            lot_okpd2 = None
            lot_qty = None
            lot_unit = None
            parsed_items: list[dict] = []
            lot_items = _child(lot_data, "lotItems")
            if lot_items is not None:
                item_rows = [c for c in lot_items if _local(c.tag) == "lotItem"]
                for item_idx, item_row in enumerate(item_rows, start=1):
                    okpd2_elem = _child(item_row, "okpd2")
                    okved2_elem = _child(item_row, "okved2")
                    okei_elem = _child(item_row, "okei")
                    item_okpd2 = _text(_child(okpd2_elem, "code"))
                    item_okpd2_name = _text(_child(okpd2_elem, "name"))
                    item_okved2 = _text(_child(okved2_elem, "code"))
                    item_okved2_name = _text(_child(okved2_elem, "name"))
                    item_qty = _parse_float(_text(_child(item_row, "qty")))
                    item_unit_code = _text(_child(okei_elem, "code"))
                    item_unit = _text(_child(okei_elem, "name"))
                    if item_idx == 1:
                        lot_okpd2 = item_okpd2
                        lot_qty = item_qty
                        lot_unit = item_unit
                    if okpd2_first is None and item_okpd2:
                        okpd2_first = item_okpd2

                    item_regime = {}
                    for source_tag, code in (
                        ("prohibitionNationalRegime", "prohibition"),
                        ("constraintNationalRegime", "restriction"),
                        ("exceptionNationalRegime", "exception"),
                    ):
                        flag = _parse_bool(_text(_child(item_row, source_tag)))
                        if flag is True:
                            national_regime.add(code)
                        if flag is not None:
                            national_regime_seen = True
                            item_regime[code] = flag

                    # raw_data сохраняет и те элементы XML lotItem, для
                    # которых пока нет отдельных типизированных колонок.
                    parsed_items.append({
                        "guid": _text(_child(item_row, "guid")),
                        "ordinal_number": _text(_child(item_row, "ordinalNumber")) or str(item_idx),
                        "name": item_okpd2_name or subject,
                        "okpd2": item_okpd2,
                        "okpd2_name": item_okpd2_name,
                        "okved2": item_okved2,
                        "okved2_name": item_okved2_name,
                        "quantity": item_qty,
                        "unit_code": item_unit_code,
                        "unit": item_unit,
                        "national_regime": item_regime,
                        "raw_data": _xml_to_json(item_row),
                    })

            lots.append({
                "lot_number": ordinal,
                "subject": subject,
                "procurement_category": _classify_procurement_category(subject),
                "procurement_direction": _classify_procurement_direction(subject),
                "nmck": initial_sum,
                "okpd2": lot_okpd2,
                "ktru": None,
                "quantity": lot_qty,
                "unit": lot_unit,
                "items": parsed_items,
            })

    data_dict = {
        "subject": name or "",
        "procurement_category": _classify_procurement_category(name),
        "procurement_direction": _classify_procurement_direction(name),
        "registration_number": registration_number,
        "purchase_method_code": _text(_child(data, "purchaseMethodCode")),
        "purchase_code_name": purchase_code_name,
        "version": _text(_child(data, "version")),
        "modification_description": _text(_child(data, "modificationDescription")),
        "is_lot_oriented": _parse_bool(_text(_child(data, "isLotOriented"))),
        "cancelled": cancelled,
        "emergency": _parse_bool(_descendant_text(data, {"emergency"})),
        "joint_purchase": _parse_bool(_descendant_text(data, {"jointPurchase"})),
        "centralized": _parse_bool(_descendant_text(data, {"centralized"})),
        "delivery_place_indication": _descendant_text(data, {"deliveryPlaceIndication"}),
        "change_decision_date": _descendant_text(data, {"changeDecisionDate"}),
        "antimonopoly_decision_taken": _parse_bool(_descendant_text(data, {"antimonopolyDecisionTaken"})),
        "subcontractors_requirement": (
            True if any(sme_involvement_flags) else False
            if sme_involvement_flags and len(set(sme_involvement_flags)) == 1
            else None
        ),
        # Полный JSON исходного purchaseNoticeData: сохраняем поля XSD,
        # которым пока не соответствуют отдельные колонки Tender (условия
        # оплаты, аванс, отдельные требования и т. п.). Повторяющиеся XML-
        # элементы не теряются, подписи и base64 исключены.
        "source_xml": _xml_to_json(data),
        "documentation_delivery": _xml_to_json(_child(data, "documentationDelivery")),
        "application_submission_place": _text(_child(data, "applSubmisionPlace")),
        "summing_up_place": _text(_child(data, "placingProcedure", "summingupPlace")),
        # .value, не сам enum — card.data должен оставаться JSON-сериализуемым
        # (уходит целиком в TenderOrigin.raw_payload), тот же приём, что и в
        # eis.py.
        "status": status.value,
        "procedure_type": procedure_type.value,
        "nmck": nmck_total if nmck_found else None,
        "currency": currency_code,
        "publish_date_raw": publish_date_raw,
        "submission_end_date_raw": submission_end_date_raw,
        "submission_start_date_raw": submission_start_date_raw,
        "procedure_date_raw": procedure_date_raw,
        "results_date_raw": results_date_raw,
        "region": region,
        "delivery_address": region_delivery,
        "delivery_region": delivery_region,
        "sme_only": (all(sme_flags) if sme_flags and len(set(sme_flags)) == 1 else None),
        "sme_participation_mode": (
            "exclusive" if sme_flags and len(set(sme_flags)) == 1 and all(sme_flags)
            else "mixed" if sme_flags and len(set(sme_flags)) > 1
            else "required_involvement" if any(sme_involvement_flags)
            else "unrestricted" if sme_flags and len(set(sme_flags)) == 1
            else None
        ),
        "participant_requirements": (
            "Только субъекты МСП" if sme_flags and all(sme_flags)
            else "Требуется привлечение субъектов МСП к исполнению договора"
            if any(sme_involvement_flags)
            else "Ограничение по СМП применяется не ко всем лотам"
            if sme_flags and len(set(sme_flags)) > 1
            else None
        ),
        "national_regime": sorted(national_regime) if national_regime_seen else None,
        "national_regime_known": True if national_regime_seen else None,
        "okpd2": okpd2_first,
        "contact_person": contact_person,
        "contact_phone": contact_phone,
        "contact_email": contact_email,
        "platform_name": platform_name,
        "platform_url": platform_url,
        # Приоритетная ссылка — urlVSRZ (карточка закупки на ЭТП); urlEIS
        # сохраняется в raw_payload отдельно как href_eis, поскольку ведёт
        # в приватный раздел ЕИС и может требовать авторизации.
        "href": url_vsrz or url_eis,
        "href_eis": url_eis,
        "href_etp": url_vsrz,
        "__source_xml__": raw.decode("utf-8-sig", errors="replace"),
    }

    return RawTenderCard(
        external_id=registration_number or str(uuid.uuid4()),
        registry_number=registration_number,
        data=data_dict,
        fetched_at=datetime.now(timezone.utc),
        documents=documents,
        lots=lots,
        customer=customer,
    )


def _xml_to_json(element: ET.Element | None):
    """Сохраняет XML-структуру в JSON, не теряя повторяющиеся элементы.

    Криптографические подписи не нужны для поиска и аналитики; их исключаем,
    чтобы не раздувать JSON десятками килобайт base64 на каждый документ.
    Все остальные неизвестные поля сохраняются без привязки к конкретному type.
    """
    if element is None:
        return None
    children = [child for child in element if _local(child.tag) != "cryptoSigns"]
    attributes = {f"@{_local(key)}": value for key, value in element.attrib.items()}
    if not children:
        value = (element.text or "").strip()
        if not attributes:
            return value or None
        if value:
            attributes["#text"] = value
        return attributes
    result: dict = {}
    for child in children:
        key = _local(child.tag)
        value = _xml_to_json(child)
        if key in result:
            if not isinstance(result[key], list):
                result[key] = [result[key]]
            result[key].append(value)
        else:
            result[key] = value
    text_value = (element.text or "").strip()
    if text_value:
        result["#text"] = text_value
    result.update(attributes)
    return result


def _protocol_bool(value: str | None) -> bool | None:
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized in {"t", "true", "1", "yes", "y"}:
        return True
    if normalized in {"n", "false", "0", "no"}:
        return False
    return None


def _protocol_int(value: str | None) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _clean_protocol_type_name(value: str | None) -> str | None:
    if not value:
        return value
    cleaned = re.sub(r"/?pID\d+pID/?", "", value)
    cleaned = re.sub(r"<[^>]+>", "", cleaned)
    return cleaned.strip() or None


def _parse_223_protocol_xml(raw: bytes, *, source_document_type: str | None = None) -> dict:
    """Разбирает публичные purchaseProtocol, purchaseProtocolPAEP и отмены.

    Основа — реальные XML из отдельной выборки ЕИС 223-ФЗ (TFF-16.2).
    Код type/typeName — тип формы протокола, а не documentType223 из NSI.
    Весь неизвестный payload сохраняется в raw_data, поэтому новые формы
    протоколов не приводят к потере данных.
    """
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ConnectorError(f"Не удалось разобрать XML протокола 223-ФЗ: {exc}") from exc

    root_name = _local(root.tag)
    data_names = {
        "purchaseProtocol": "purchaseProtocolData",
        "purchaseProtocolPAEP": "purchaseProtocolPAEPData",
        "protocolCancellation": "protocolCancellationData",
        "protocolLotAllocation": "protocolLotAllocationData",
    }
    data_name = data_names.get(root_name)
    if data_name is None:
        raise ConnectorError(f"Неподдерживаемый корневой элемент протокола 223-ФЗ: {root_name}")

    body = _child(root, "body")
    item = next((node for node in body or [] if _local(node.tag) == "item"), None)
    data = _child(item, data_name)
    if data is None and root_name == "protocolLotAllocation":
        # В справочнике ЕИС это отдельный публичный документ о выделении лотов.
        # Его XSD отличается от purchaseProtocol; не предполагаем точное имя
        # внутреннего элемента, а сохраняем фактический Data-блок целиком.
        data = next(
            (node for node in item or [] if _local(node.tag).lower().endswith("data")),
            None,
        )
        if data is None and item is not None and len(item) == 1:
            data = item[0]
    if data is None:
        raise ConnectorError(f"В XML {root_name} не найден {data_name}")

    purchase_info = _child(data, "purchaseInfo")
    purchase_number = (
        _text(_child(purchase_info, "purchaseNoticeNumber"))
        or _text(_child(data, "purchaseNoticeNumber"))
    )
    if not purchase_number:
        raise ConnectorError(f"В XML {root_name} отсутствует purchaseNoticeNumber")

    is_cancellation = root_name == "protocolCancellation"
    is_paep = root_name == "purchaseProtocolPAEP"
    is_lot_allocation = root_name == "protocolLotAllocation"
    protocol_info = _child(data, "protocolInfo") if is_cancellation else None

    protocol_number = (
        _text(_child(protocol_info, "registrationNumber"))
        if is_cancellation else _text(_child(data, "registrationNumber"))
    )
    type_code = _text(_child(data, "type"))
    type_name = _clean_protocol_type_name(
        _text(_child(protocol_info, "typeName")) if is_cancellation
        else _text(_child(data, "typeName"))
    )
    if is_cancellation:
        protocol_type = "cancellation"
    elif is_lot_allocation:
        protocol_type = "lot_allocation"
    elif type_name and any(word in type_name.casefold() for word in ("итог", "подведен", "подведён")):
        protocol_type = "final"
    elif is_paep:
        protocol_type = "paep"
    else:
        protocol_type = f"223:{type_code or root_name}"

    zone_offset = _protocol_int(_text(_child(data, "customer", "mainInfo", "timeZone", "offset")))

    def with_customer_timezone(value: str | None) -> str | None:
        if value and len(value) > 10 and not any(mark in value[10:] for mark in ("+", "-", "Z")):
            # В публичных XML 223-ФЗ дата-время обычно без offset. Берём
            # смещение из фактического timeZone заказчика (offset от МСК).
            if zone_offset is not None and -12 <= zone_offset <= 12:
                total_offset = 3 + zone_offset
                sign = "+" if total_offset >= 0 else "-"
                return f"{value}{sign}{abs(total_offset):02d}:00"
        return value

    protocol_date = with_customer_timezone(
        _text(_child(data, "publicationDateTime"))
        or _text(_child(data, "protocolSignDate"))
        or _text(_child(data, "cancellationDate"))
    )
    # В purchaseProtocol поле procedureDate — фактическая дата проведения
    # процедуры. Это не дата публикации итогового протокола и не summingupDateTime.
    # Сохраняем отдельно, чтобы график дат и напоминания об аукционе по 223-ФЗ
    # использовали первичный источник, а не подменяли её датой итогов.
    procedure_date = with_customer_timezone(_text(_child(data, "procedureDate")))

    cancellation_date = _text(_child(data, "cancellationDate")) if is_cancellation else None
    if cancellation_date and len(cancellation_date) > 10 and not any(
        mark in cancellation_date[10:] for mark in ("+", "-", "Z")
    ):
        zone_offset = _protocol_int(_text(_child(data, "customer", "mainInfo", "timeZone", "offset")))
        if zone_offset is not None and -12 <= zone_offset <= 12:
            total_offset = 3 + zone_offset
            sign = "+" if total_offset >= 0 else "-"
            cancellation_date += f"{sign}{abs(total_offset):02d}:00"

    source_guid = (
        _text(_child(root, "header", "guid"))
        or _text(_child(data, "guid"))
        or _text(_child(item, "guid"))
    )

    attachments: list[dict] = []
    attachments_block = _child(data, "attachments")
    if attachments_block is not None:
        for document in attachments_block:
            if _local(document.tag) != "document":
                continue
            url = _text(_child(document, "url"))
            file_name = _text(_child(document, "fileName"))
            content_uid = _text(_child(document, "contentUid"))
            description = _text(_child(document, "description"))
            if not any((url, file_name, content_uid)):
                continue
            attachments.append({
                "file_name": file_name or "Документ протокола",
                "url": url,
                "doc_kind_name": description,
                "doc_description": description,
                "content_uid": content_uid,
                "doc_date": _text(_child(document, "createDateTime")),
                "file_size": None,
            })

    lots: list[dict] = []
    applications: list[dict] = []
    applications_block = _child(data, "lotApplicationsList")
    if applications_block is not None:
        for lot_block in applications_block:
            if _local(lot_block.tag) != "protocolLotApplications":
                continue
            lot_elem = _child(lot_block, "lot")
            if lot_elem is None:  # purchaseProtocolPAEP хранит поля лота прямо в protocolLotApplications
                lot_elem = lot_block
            lot_raw = _xml_to_json(lot_elem) or {}
            currency = _text(_child(lot_elem, "currency", "code"))
            lot_guid = _text(_child(lot_elem, "guid"))
            lot_ordinal = _text(_child(lot_elem, "ordinalNumber"))
            lot_subject = _text(_child(lot_elem, "subject"))
            lot_item = {
                "guid": lot_guid,
                "ordinal_number": lot_ordinal,
                "subject": lot_subject,
                "initial_sum": _parse_float(_text(_child(lot_elem, "initialSum"))),
                "currency": currency,
                "lot_parameters": _xml_to_json(_child(lot_block, "lotParameters")),
                "non_price": _xml_to_json(_child(lot_block, "nonPrice")),
                "raw_data": lot_raw,
                "applications": [],
            }

            for app_elem in lot_block.iter():
                if _local(app_elem.tag) != "application":
                    continue
                supplier_elem = _child(app_elem, "supplierInfo") or _child(app_elem, "provider")
                rating_raw = _text(_child(app_elem, "rating"))
                accepted_raw = (
                    _text(_child(app_elem, "considerationResultInfo", "accepted"))
                    or _text(_child(app_elem, "accepted"))
                    or _text(_child(app_elem, "qualyfingCompetitionInfo", "accepted"))
                )
                winner_raw = _text(_child(app_elem, "winnerIndication"))
                price_raw = (
                    _text(_child(app_elem, "price"))
                    or _text(_child(app_elem, "priceInfo", "price"))
                    or _text(_child(app_elem, "lastPrice"))
                )
                app_data = {
                    "lot_guid": lot_guid,
                    "lot_number": lot_ordinal,
                    "lot_subject": lot_subject,
                    "app_number": _text(_child(app_elem, "applicationNumber")),
                    "app_date": _text(_child(app_elem, "applicationDate")),
                    "final_price": _parse_float(price_raw),
                    "price": _parse_float(_text(_child(app_elem, "price"))),
                    "additional_price": _parse_float(_text(_child(app_elem, "additionalPrice"))),
                    "last_price": _parse_float(_text(_child(app_elem, "lastPrice"))),
                    "rating": _protocol_int(rating_raw),
                    "assessment_result": _text(_child(app_elem, "assessmentResult")),
                    "accepted_raw": accepted_raw,
                    "admitted": _protocol_bool(accepted_raw),
                    "winner_indication": winner_raw,
                    "is_winner": _protocol_bool(winner_raw),
                    "supplier": _xml_to_json(supplier_elem),
                    "commission_decision": _text(_child(app_elem, "commissionDecision")),
                    "commission_decision_place": _text(_child(app_elem, "commissionDecisionPlace")),
                    "contract_signed": _protocol_bool(_text(_child(app_elem, "contractSigned"))),
                    "raw_data": _xml_to_json(app_elem),
                }
                applications.append(app_data)
                lot_item["applications"].append(app_data)
            lots.append(lot_item)

    # Итоговая цена определяется только при наличии признака победителя
    # либо явного первого места среди допущенных. Не угадываем победителя
    # по минимальной цене: в 223-ФЗ могут действовать неценовые критерии.
    winners = [
        app for app in applications
        if app.get("is_winner") is True
        or (app.get("rating") == 1 and app.get("admitted") is True)
    ]
    if not winners and is_paep and len(applications) == 1:
        # PAEP — отдельный документ о закупке у единственного поставщика;
        # lastPrice в нём является ценой предложения этого поставщика.
        winners = applications

    final_price = winners[0].get("final_price") if len(winners) == 1 else None
    supplier_inns: set[str] = set()
    identified_applications = 0
    for app in applications:
        supplier = app.get("supplier") or {}
        if isinstance(supplier, dict):
            supplier_main = supplier.get("mainInfo") if isinstance(supplier.get("mainInfo"), dict) else supplier
            inn = str(supplier_main.get("inn") or "").strip()
            if inn:
                supplier_inns.add(inn)
                identified_applications += 1
    # Считаем уникальные организации, только если ИНН раскрыт по каждой
    # заявке. Если часть заявок обезличена, сохраняем число строк заявок,
    # не выдавая частичный список раскрытых ИНН за полное число участников.
    # Количество участников считаем достоверным только тогда, когда ИНН
    # раскрыт по каждой заявке. Число строк заявок не равно числу участников:
    # один поставщик может подать заявки по нескольким лотам.
    participants_count = (
        len(supplier_inns)
        if applications and identified_applications == len(applications) and supplier_inns
        else None
    )
    cancellation_reason = _text(_child(data, "cancellationReason")) if is_cancellation else None

    return {
        "purchase_number": purchase_number,
        "protocol_number": protocol_number,
        "protocol_date": protocol_date,
        "procedure_date": procedure_date,
        "final_price": final_price if protocol_type == "final" else None,
        "participants_count": participants_count,
        "commission_members": [],
        "applications": applications,
        "protocol_type": protocol_type,
        "source_document_type": source_document_type,
        "source_document_guid": source_guid,
        "source_type_code": type_code,
        "source_type_name": (
            f"Отмена: {type_name}" if is_cancellation and type_name
            else type_name
        ) or (
            "Протокол проведения закупки у единственного поставщика" if is_paep
            else "Сведения о выделении лотов в отдельный протокол" if is_lot_allocation
            else root_name
        ),
        "cancellation_reason": cancellation_reason,
        "cancellation_date": cancellation_date,
        "attachments": attachments,
        "file_url": attachments[0]["url"] if attachments else None,
        "lots": lots,
        "raw_data": {
            **(_xml_to_json(data) or {}),
            "__source_xml__": raw.decode("utf-8-sig", errors="replace"),
        },
        "is_final": protocol_type == "final",
    }



class Eis223Connector(BaseConnector):
    code = "eis223"
    name = "ЕИС 223-ФЗ (zakupki.gov.ru)"

    def __init__(self) -> None:
        self.settings = get_settings()
        self.client = EisClient()
        self._card_cache: dict[str, RawTenderCard] = {}
        self.last_sync_errors: list[str] = []
        self.last_protocol_errors: list[str] = []

    def _regions(self) -> list[str]:
        raw_regions = getattr(self.settings, "eis_org_regions", "") or ""
        configured = [value.strip() for value in raw_regions.split(",") if value.strip()]
        if configured:
            return list(dict.fromkeys(configured))
        legacy_region = getattr(self.settings, "eis_org_region", "") or ""
        return [legacy_region] if legacy_region else ["99"]

    def _require_config(self) -> None:
        if not self.settings.eis_token:
            raise ConnectorUnavailableError(
                "EIS_TOKEN не задан — тот же токен, что и для 44-ФЗ "
                "(pmd.zakupki.gov.ru/pmd/lk/token), новый токен для 223-ФЗ не нужен"
            )
        if not self._regions():
            raise ConnectorUnavailableError(
                "Не задан EIS_ORG_REGION или EIS_ORG_REGIONS — укажите коды регионов по КЛАДР"
            )

    def _default_exact_date(self) -> str:
        return self._exact_date_for(None)

    def _exact_date_for(self, since: datetime | None) -> str:
        day = (since or (datetime.now(timezone.utc) - timedelta(days=1))).date()
        return f"{day.isoformat()}+03:00"

    async def check_health(self) -> None:
        self._require_config()
        await self._fetch_archive_urls(
            exact_date=self._default_exact_date(),
            document_types=[self.settings.eis_document_types_223[0]],
            region=self._regions()[0],
        )

    async def _fetch_archive_urls(
        self, *, exact_date: str, document_types: list[str] | None = None, region: str | None = None
    ) -> list[str]:
        """
        Один обход всех актуальных documentType223 (см. докстринг модуля,
        п.2) за ОДНУ дату — объединённый список archiveUrl по всем кодам.
        """
        urls: list[str] = []
        for document_type223 in (document_types if document_types is not None else self.settings.eis_document_types_223):
            envelope = _build_get_docs_by_org_region_envelope_223(
                token=self.settings.eis_token,
                region=region or self._regions()[0],
                subsystem_type=self.settings.eis_subsystem_type_223,
                document_type223=document_type223,
                exact_date=exact_date,
            )
            response = await self.client.get_docs_ip(envelope)
            if response.status_code != 200:
                raise ConnectorUnavailableError(
                    f"ЕИС вернула HTTP {response.status_code} для documentType223={document_type223}: "
                    f"{response.body[:500]}"
                )

            try:
                root = ET.fromstring(response.body)
            except ET.ParseError as exc:
                raise ConnectorError(f"Не удалось разобрать ответ ЕИС как XML: {exc}") from exc

            body = _child(root, "Body") or root
            resp_elem = next((c for c in body if _local(c.tag).endswith("getDocsByOrgRegionResponse")), None)
            if resp_elem is None:
                raise ConnectorError(f"Неожиданный формат ответа ЕИС: {response.body[:500]}")

            error_info = _child(resp_elem, "dataInfo", "errorInfo")
            if error_info is not None:
                code = _text(_child(error_info, "code"))
                message = _text(_child(error_info, "message"))
                raise ConnectorUnavailableError(f"ЕИС вернула ошибку {code}: {message}")

            no_data = _child(resp_elem, "dataInfo", "noData")
            if no_data is not None:
                continue

            data_info = _child(resp_elem, "dataInfo")
            urls.extend(_text(c) for c in (data_info or []) if _local(c.tag) == "archiveUrl" and _text(c))

        return urls


    async def fetch_protocols(self, *, since: datetime | None = None) -> list[dict]:
        """Загружает публичные протоколы 223-ФЗ и события их отмены из всех настроенных регионов."""
        self._require_config()
        self.last_protocol_errors = []
        self.last_protocol_type_stats = {}
        exact_date = self._exact_date_for(since)
        document_types = self.settings.eis_document_types_223_protocols
        if not document_types:
            raise ConnectorUnavailableError("Не настроены documentType223 для протоколов")

        archives: dict[str, tuple[str, str]] = {}
        errors: list[str] = []
        successful_types = 0
        for region in self._regions():
            for document_type in document_types:
                stat = self.last_protocol_type_stats.setdefault(document_type, {"requests_ok": 0, "archives": 0, "xml_parsed": 0, "errors": 0})
                try:
                    urls = await self._fetch_archive_urls(
                        exact_date=exact_date,
                        document_types=[document_type],
                        region=region,
                    )
                    successful_types += 1
                    stat["requests_ok"] += 1
                    stat["archives"] += len(urls)
                    for url in urls:
                        archives.setdefault(url, (document_type, region))
                except (ConnectorError, EisClientError) as exc:
                    stat["errors"] += 1
                    errors.append(f"{region}/{document_type}: {exc}")
                    logger.warning(
                        "[eis223] не удалось получить тип протокола %s для региона %s: %s",
                        document_type, region, exc,
                    )

        if errors:
            self.last_protocol_errors.extend(errors)
            logger.warning(
                "[eis223] частичная загрузка типов протоколов: успешно %d; ошибок %d",
                successful_types, len(errors),
            )

        protocols: list[dict] = []
        for url, (document_type, region) in archives.items():
            stat = self.last_protocol_type_stats.setdefault(document_type, {"requests_ok": 0, "archives": 0, "xml_parsed": 0, "errors": 0})
            try:
                response = await self.client.download(url)
                if response.status_code != 200:
                    message = f"{region}/{document_type} {url}: HTTP {response.status_code}"
                    stat["errors"] += 1
                    self.last_protocol_errors.append(message)
                    logger.error("[eis223] архив протоколов %s вернул HTTP %s", url, response.status_code)
                    continue
                with zipfile.ZipFile(io.BytesIO(response.body)) as archive:
                    for name in archive.namelist():
                        if not name.lower().endswith(".xml"):
                            continue
                        try:
                            protocol = _parse_223_protocol_xml(
                                archive.read(name), source_document_type=document_type
                            )
                            protocol["file_url"] = url
                            protocols.append(protocol)
                            stat["xml_parsed"] += 1
                        except (ConnectorError, ET.ParseError) as exc:
                            stat["errors"] += 1
                            self.last_protocol_errors.append(f"{document_type}/{name}: {exc}")
                            logger.warning("[eis223] пропущен протокол %s: %s", name, exc)
            except (EisClientError, zipfile.BadZipFile) as exc:
                stat["errors"] += 1
                self.last_protocol_errors.append(f"{region}/{document_type} {url}: {exc}")
                logger.error("[eis223] не удалось скачать/разобрать архив протоколов %s: %s", url, exc)

        return protocols

    async def _download_and_parse_archive(self, url: str) -> list[RawTenderCard]:
        response = await self.client.download(url)
        if response.status_code != 200:
            raise EisClientError(f"Скачивание архива вернуло HTTP {response.status_code}")

        cards: list[RawTenderCard] = []
        with zipfile.ZipFile(io.BytesIO(response.body)) as zf:
            for name in zf.namelist():
                if not name.lower().endswith(".xml"):
                    continue
                raw = zf.read(name)
                try:
                    cards.append(_parse_223_notification_xml(raw))
                except ConnectorError as exc:
                    logger.warning("[eis223] пропущен файл %s в архиве: %s", name, exc)
        return cards

    async def list_tenders(self, *, since: datetime | None = None) -> list[RawTenderRef]:
        self._require_config()
        self.last_sync_errors = []
        exact_date = self._exact_date_for(since)

        document_types = self.settings.eis_document_types_223
        if not document_types:
            raise ConnectorUnavailableError("Не настроены documentType223 для извещений")

        archive_urls: list[str] = []
        errors: list[str] = []
        successful_types = 0
        for region in self._regions():
            for document_type in document_types:
                try:
                    urls = await self._fetch_archive_urls(
                        exact_date=exact_date,
                        document_types=[document_type],
                        region=region,
                    )
                    successful_types += 1
                    archive_urls.extend(urls)
                except (ConnectorError, EisClientError) as exc:
                    errors.append(f"{region}/{document_type}: {exc}")
                    logger.warning(
                        "[eis223] тип извещения %s для региона %s за %s пропущен: %s",
                        document_type, region, exact_date, exc,
                    )

        if errors:
            self.last_sync_errors.extend(errors)
            logger.warning(
                "[eis223] частичная загрузка за %s: успешно типов/регионов %d; ошибок %d",
                exact_date, successful_types, len(errors),
            )

        archive_urls = list(dict.fromkeys(archive_urls))
        refs: list[RawTenderRef] = []
        self._card_cache.clear()
        for url in archive_urls:
            try:
                cards = await self._download_and_parse_archive(url)
            except (EisClientError, zipfile.BadZipFile) as exc:
                message = f"Не удалось скачать/разобрать архив извещений 223-ФЗ {url}: {exc}"
                self.last_sync_errors.append(message)
                logger.error("[eis223] %s", message)
                continue
            for card in cards:
                self._card_cache[card.external_id] = card
                refs.append(
                    RawTenderRef(
                        external_id=card.external_id,
                        registry_number=card.registry_number,
                        title=(card.data.get("subject") or "")[:1024] or card.external_id,
                        source_url=card.data.get("href"),
                        raw_payload=card.data,
                    )
                )
        return refs

    async def get_tender_card(self, external_id: str) -> RawTenderCard:
        card = self._card_cache.get(external_id)
        if card is None:
            raise ConnectorUnavailableError(
                f"Карточка {external_id} не найдена в кэше текущего запуска синхронизации — "
                "возможно, list_tenders ещё не вызывался в этом процессе"
            )
        return card

    def extract_tender_defaults(self, card: RawTenderCard) -> dict:
        data = card.data

        # card.data хранит *_raw ISO-строки (JSON-сериализуемые, см.
        # _parse_223_notification_xml) — здесь, и только здесь, разбираем их
        # в настоящие date/datetime для реальных колонок модели Tender.
        publish_dt = _parse_dt(data.get("publish_date_raw"))
        submission_end_date, submission_end_date_has_time = _parse_date_with_time_flag(data.get("submission_end_date_raw"))
        submission_start_date, submission_start_date_has_time = _parse_date_with_time_flag(data.get("submission_start_date_raw"))
        procedure_date, procedure_date_has_time = _parse_date_with_time_flag(data.get("procedure_date_raw"))
        results_date, results_date_has_time = _parse_date_with_time_flag(data.get("results_date_raw"))

        procedure_type = (
            ProcedureType(data.get("procedure_type")) if data.get("procedure_type") else ProcedureType.OTHER
        )
        status = TenderStatus(data.get("status")) if data.get("status") else TenderStatus.PUBLISHED

        return {
            "title": (data.get("subject") or "")[:1024] or card.external_id,
            "subject": data.get("subject") or "",
            "procurement_category": data.get("procurement_category"),
            "procurement_direction": data.get("procurement_direction"),
            "law": TenderLaw.FZ_223,
            "procedure_type": procedure_type,
            "status": status,
            "nmck": data.get("nmck"),
            "currency": data.get("currency") or "RUB",
            "publish_date": publish_dt.date() if publish_dt else None,
            "submission_start_date": submission_start_date,
            "submission_start_date_has_time": submission_start_date_has_time,
            "submission_end_date": submission_end_date,
            "submission_end_date_has_time": submission_end_date_has_time,
            "procedure_date": procedure_date,
            "procedure_date_has_time": procedure_date_has_time,
            "results_date": results_date,
            "results_date_has_time": results_date_has_time,
            "region": data.get("region"),
            "delivery_address": data.get("delivery_address"),
            "delivery_region": data.get("delivery_region"),
            "sme_only": data.get("sme_only"),
            "sme_participation_mode": data.get("sme_participation_mode"),
            "participant_requirements": data.get("participant_requirements"),
            "national_regime": data.get("national_regime"),
            "national_regime_known": data.get("national_regime_known"),
            "okpd2": data.get("okpd2"),
            "contact_person": data.get("contact_person"),
            "contact_phone": data.get("contact_phone"),
            "contact_email": data.get("contact_email"),
            "source_url": data.get("href"),
            "platform_name": data.get("platform_name"),
            "platform_url": data.get("platform_url"),
        }
