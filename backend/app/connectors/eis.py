"""
Адаптер ЕИС (zakupki.gov.ru) — официальный интеграционный SOAP-интерфейс.

Структура запроса/ответа подтверждена вживую 2026-11-18 через реальный
GOST-TLS туннель (stunnel-msspi) и реальный токен: получен настоящий WSDL,
настоящая XSD-схема (getDocsIP-ws-api.xsd) и настоящий ответ сервера с
рабочей ссылкой на архив, архив скачан и разобран (87 извещений
epNotificationEF2020 за один запрос). Ключевые моменты, которых НЕТ ни в
одном публичном примере и которые стоили нескольких неверных попыток:

1. Токен передаётся НЕ HTTP-заголовком Authorization, а внутри самого SOAP-
   конверта: <soapenv:Header><individualPerson_token>...</...>.
2. "getDocsIP" — это имя сервиса/URL, а не операции. Реальные операции:
   getDocsByReestrNumber, getDocsByOrgRegion, getEADocs,
   getDocSignaturesByUrl, getPreparedPart, getNsi. Для списка свежих
   извещений используется getDocsByOrgRegionRequest.
3. Порядок полей в selectionParams жёсткий (по XSD): orgRegion ->
   subsystemType -> documentType44 -> periodInfo. Нарушение порядка даёт
   честную, но малоинформативную ошибку "Некорректный запрос. Проверьте
   тело запроса" без указания, что именно не так.
4. periodInfo/exactDate — ОДНА дата (не период from/to), со смещением
   часового пояса прямо в строке: "2026-11-17+04:00".
5. Ответ отдаёт НЕ карточку закупки напрямую, а ссылку(и) archiveUrl на zip-
   архив. Архив скачивается отдельным GET (см. EisClient.download), и может
   содержать МНОГО XML-файлов извещений за один запрос (а не один) —
   поэтому list_tenders() скачивает и разбирает архив(ы) целиком и
   кэширует карточки в памяти, а get_tender_card() отдаёт их из кэша
   (повторное скачивание архива на каждую запись было бы расточительным
   и, что важнее, архив по той же ссылке не обязан быть переполучаемым).
6. GET-скачивание архива требует отдельный HTTP-заголовок
   individualPerson_token (не Bearer/Authorization).

Разбор XML извещений epNotificationEF2020, epNotificationOK2020,
epNotificationZK2020 и epNotificationEP2020 выполняется одним парсером
по общей структуре epNotification*. Лоты и результаты закупки
(протоколы/контракты) обрабатываются отдельными типами документов;
протоколы пока подтверждены только для epProtocolEF2020Final.
"""

from __future__ import annotations

import io
import logging
import uuid
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta, timezone

from app.config import get_settings
from app.connectors.base import (
    BaseConnector,
    ConnectorError,
    ConnectorUnavailableError,
    RawTenderCard,
    RawTenderRef,
)
from app.models.enums import ProcedureType, TenderLaw, TenderStatus
from app.services.eis_client import EisClient, EisClientError

logger = logging.getLogger("connectors.eis")

OOS_NS_HINT = "zakupki.gov.ru/oos"  # для различения вложенных одноимённых тегов не требуется — см. _child

PLACING_WAY_TO_PROCEDURE_TYPE = {
    "EAP20": ProcedureType.ELECTRONIC_AUCTION,
    "EA": ProcedureType.ELECTRONIC_AUCTION,
    "OK": ProcedureType.OPEN_TENDER,
    "OK20": ProcedureType.OPEN_TENDER,
    "ZK": ProcedureType.REQUEST_FOR_QUOTATIONS,
    "ZK20": ProcedureType.REQUEST_FOR_QUOTATIONS,
    "ZP": ProcedureType.REQUEST_FOR_PROPOSALS,
    "ZP20": ProcedureType.REQUEST_FOR_PROPOSALS,
    "EP": ProcedureType.SINGLE_SUPPLIER,
}


def _local(tag: str) -> str:
    return tag.split("}")[-1] if "}" in tag else tag


def _child(elem: ET.Element | None, *local_names: str) -> ET.Element | None:
    """Идёт по дереву по цепочке локальных имён тегов (без учёта namespace-префикса)."""
    current = elem
    for name in local_names:
        if current is None:
            return None
        current = next((c for c in current if _local(c.tag) == name), None)
    return current


def _text(elem: ET.Element | None) -> str | None:
    if elem is None or elem.text is None:
        return None
    text = elem.text.strip()
    return text or None


def _descendant_text(elem: ET.Element | None, names: set[str]) -> str | None:
    if elem is None:
        return None
    for node in elem.iter():
        if _local(node.tag) in names:
            value = _text(node)
            if value:
                return value
    return None


def _xml_element_to_dict(elem: ET.Element | None):
    """JSON-представление XML без криптографических подписей и бинарных блоков."""
    if elem is None:
        return None
    if _local(elem.tag).lower() in {"cryptosigns", "signature", "signaturevalue", "sign"}:
        return None
    children = [
        (_local(child.tag), _xml_element_to_dict(child))
        for child in elem
        if _local(child.tag).lower() not in {"cryptosigns", "signature", "signaturevalue", "sign"}
    ]
    if not children:
        return _text(elem)
    result = {}
    if elem.attrib:
        result["_attributes"] = dict(elem.attrib)
    for name, value in children:
        if name in result:
            if not isinstance(result[name], list):
                result[name] = [result[name]]
            result[name].append(value)
        else:
            result[name] = value
    own_text = _text(elem)
    if own_text:
        result["_text"] = own_text
    return result


def _guess_region(post_address: str | None) -> str | None:
    """Грубая эвристика: берём сегмент адреса после ведущего индекса до первой запятой."""
    if not post_address:
        return None
    parts = [p.strip() for p in post_address.split(",")]
    for part in parts:
        if part and not part.isdigit():
            return part
    return None


def _build_get_docs_by_org_region_envelope(
    *,
    token: str,
    region: str,
    subsystem_type: str,
    document_type44: str,
    exact_date: str,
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
        <documentType44>{document_type44}</documentType44>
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


def _parse_date_only(value: str | None) -> datetime | None:
    if not value:
        return None
    # xs:date допускает как чистую дату YYYY-MM-DD, так и дату со смещением
    # YYYY-MM-DD+04:00. Сначала отделяем фиксированную 10-символьную дату:
    # поиск последнего '-' в исходной строке ошибочен — он находит дефис
    # между месяцем и днём и ломает обычный формат YYYY-MM-DD.
    import re

    value = value.strip()
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})(Z|[+-]\d{2}:\d{2})?", value)
    if not match:
        return None
    date_part, offset = match.groups()
    suffix = "+00:00" if offset == "Z" else (offset or "")
    # Полночь здесь только техническое значение для DateTime-колонки.
    # has_time=False не позволяет отображать её как фактическое время.
    return _parse_dt(f"{date_part}T00:00:00{suffix}")


def _parse_date_with_time_flag(value: str | None) -> tuple[datetime | None, bool]:
    """
    Честный разбор дат procedureInfo (biddingDate/summarizingDate): реальный
    формат ЕИС — xs:date БЕЗ времени ("2026-12-02+04:00"), а не datetime
    (подтверждено на двух независимых реальных извещениях, 2026-11-25 и
    2026-11-27). Раньше код дорисовывал фиктивные 00:00 и показывал их
    пользователю как настоящее время — реальный баг, описанный в правках
    пользователя (п.6: "не выдумывать время, которого нет в источнике").

    Возвращает (значение_для_хранения, has_time). has_time=False означает,
    что хранимое значение — просто дата (время — техническая заглушка
    00:00, НЕ показывать); фронтенд обязан ориентироваться на
    Tender.procedure_date_has_time/results_date_has_time, а не на наличие
    самого значения.
    """
    if not value:
        return None, False
    if "T" in value:
        return _parse_dt(value), True
    return _parse_date_only(value), False


def _classify_procurement_category(subject: str | None) -> str | None:
    """Conservative lot/tender category inference; ambiguous wording stays unknown.

    Values are stable API codes: goods, work, service. We only classify explicit
    procurement wording; absence of a match is not interpreted as any category.
    """
    import re

    value = " ".join((subject or "").lower().split())
    if not value:
        return None

    service_patterns = (
        r"оказани[ея] услуг", r"услуг[аи] по", r"услуги на",
        r"техническ\w* обслуживан", r"транспортн\w* услуг",
        r"перевозк", r"аренд", r"охран", r"уборк", r"обучен",
        r"консультац", r"эксплуатац", r"содержан", r"организац\w* питан",
        r"дезинфекц", r"медицинск\w* осмотр",
    )
    work_patterns = (
        r"выполнени[ея] работ", r"строительств", r"капитальн\w* ремонт",
        r"текущ\w* ремонт", r"ремонт\w*", r"монтаж\w*", r"реконструкц",
        r"благоустройств", r"демонтаж", r"снос здан", r"проектирован",
    )
    goods_patterns = (
        r"поставк", r"приобретени", r"закупк\w* товар", r"товар\w*",
        r"оборудован", r"материал\w*", r"издели", r"комплектующ",
        r"лекарственн", r"топлив", r"мебел", r"канцеляр",
    )
    matches = {
        category
        for category, patterns in (
            ("service", service_patterns),
            ("work", work_patterns),
            ("goods", goods_patterns),
        )
        if any(re.search(pattern, value) for pattern in patterns)
    }
    return next(iter(matches)) if len(matches) == 1 else None


def _classify_procurement_direction(subject: str | None) -> str | None:
    """Conservative high-level business direction; ambiguous objects stay unknown."""
    import re

    value = " ".join((subject or "").lower().split())
    if not value:
        return None
    if any(re.search(pattern, value) for pattern in (
        r"оказани[ея] услуг", r"услуг[аи] по", r"техническ\w* обслуживан",
        r"консультац", r"перевозк", r"аренд", r"охран", r"уборк",
    )):
        return "services"
    if any(re.search(pattern, value) for pattern in (
        r"строительств", r"капитальн\w* ремонт", r"текущ\w* ремонт",
        r"ремонт\w*", r"монтаж\w*", r"реконструкц", r"благоустройств",
        r"демонтаж", r"снос здан",
    )):
        return "construction"
    if any(re.search(pattern, value) for pattern in (
        r"строительн\w* материал", r"материал\w*", r"сырь", r"кабел",
        r"труб\w*", r"металлопрокат", r"бетон", r"песок", r"щебен",
        r"цемент", r"арматур", r"пиломатериал", r"древесин",
    )):
        return "materials"
    if any(re.search(pattern, value) for pattern in (
        r"оборудован", r"насос", r"станок", r"компьютер", r"оргтехник",
        r"автомобил", r"транспортн\w* средств", r"медицинск\w* техник",
    )):
        return "equipment"
    return None


def _parse_notification_xml(raw: bytes) -> RawTenderCard:
    """Разбор одного XML-файла epNotificationEF2020 из архива getDocsByOrgRegion."""
    root = ET.fromstring(raw)
    notice = next((c for c in root if _local(c.tag).startswith("epNotification")), None)
    if notice is None:
        raise ConnectorError("В XML не найден корневой элемент epNotification*")

    common = _child(notice, "commonInfo")
    purchase_number = _text(_child(common, "purchaseNumber"))
    if not purchase_number:
        raise ConnectorError("В извещении отсутствует purchaseNumber")

    subject = _text(_child(common, "purchaseObjectInfo")) or ""
    href = _text(_child(common, "href"))
    publish_dt_raw = _text(_child(common, "publishDTInEIS"))
    placing_way_code = _text(_child(common, "placingWay", "code"))
    procedure_type = PLACING_WAY_TO_PROCEDURE_TYPE.get(placing_way_code or "", ProcedureType.OTHER)

    responsible_org = _child(_child(notice, "purchaseResponsibleInfo"), "responsibleOrgInfo")
    customer_inn = _text(_child(responsible_org, "INN"))
    customer_kpp = _text(_child(responsible_org, "KPP"))
    customer_name = _text(_child(responsible_org, "shortName")) or _text(_child(responsible_org, "fullName"))
    customer_full_name = _text(_child(responsible_org, "fullName"))
    customer_address = _text(_child(responsible_org, "postAddress"))

    # Контактное лицо, отвечающее за закупку — отдельный блок от
    # responsibleOrgInfo (там только реквизиты организации): лежит в
    # purchaseResponsibleInfo/responsibleInfo/contactPersonInfo
    # (lastName/firstName/middleName) + contactEMail/contactPhone как
    # соседние поля. Подтверждено на реальном извещении 2026-11-25.
    responsible_info = _child(_child(notice, "purchaseResponsibleInfo"), "responsibleInfo")
    contact_person_info = _child(responsible_info, "contactPersonInfo")
    contact_person_parts = [
        _text(_child(contact_person_info, "lastName")),
        _text(_child(contact_person_info, "firstName")),
        _text(_child(contact_person_info, "middleName")),
    ]
    contact_person = " ".join(p for p in contact_person_parts if p) or None
    contact_email = _text(_child(responsible_info, "contactEMail"))
    contact_phone = _text(_child(responsible_info, "contactPhone"))

    notification_info = _child(notice, "notificationInfo")
    procedure_info = _child(notification_info, "procedureInfo")
    collecting_info = _child(procedure_info, "collectingInfo")
    # Реальный баг (найден 2026-11-25 по живой обратной связи): startDT
    # (дата начала подачи заявок) вообще не разбирался — только endDT.
    submission_start_raw = _text(_child(collecting_info, "startDT"))
    submission_end_raw = _text(_child(collecting_info, "endDT"))
    # biddingDate и summarizingDate приходят как xs:date со смещением, БЕЗ
    # времени ("2026-12-02+04:00") — это и есть причина, по которой
    # предыдущее "исправление" даты аукциона всё равно не работало: в
    # extract_tender_defaults использовался datetime.fromisoformat
    # напрямую, который не понимает дату без времени и тихо возвращал None.
    # Нужен именно _parse_date_only (см. ниже), не _parse_dt.
    bidding_date_raw = _text(_child(procedure_info, "biddingDate"))
    # Дата подведения итогов определения поставщика — подтверждено
    # реальным извещением и скриншотом страницы ЕИС (2026-11-25), отдельное
    # поле от даты аукциона.
    summarizing_date_raw = _text(_child(procedure_info, "summarizingDate"))

    max_price_info = _child(_child(notification_info, "contractConditionsInfo"), "maxPriceInfo")
    nmck_raw = _text(_child(max_price_info, "maxPrice"))
    currency_code = _text(_child(_child(max_price_info, "currency"), "code")) or "RUB"

    region = None
    delivery_places = _child(notification_info, "purchaseObjectsInfo")
    # GAR-адрес места поставки лежит глубоко внутри customerRequirementsInfo ->
    # customerRequirementInfo -> contractConditionsInfo -> deliveryPlacesInfo ->
    # byGARInfo -> GARAddress; ищем по вложенной цепочке через первый уровень.
    customer_requirements = _child(notification_info, "customerRequirementsInfo", "customerRequirementInfo")
    contract_conditions = _child(customer_requirements, "contractConditionsInfo")
    gar_info = _child(contract_conditions, "deliveryPlacesInfo", "byGARInfo", "GARInfo")
    region = _text(_child(gar_info, "GARAddress")) or _guess_region(customer_address)

    # Электронная площадка — commonInfo/ETP (подтверждено реальным
    # извещением, 2026-11-27): code/name/url. url здесь — домашняя страница
    # площадки (например, roseltorg.ru), а не ссылка на конкретную закупку;
    # прямая ссылка на страницу ЭТОЙ закупки — это уже распарсенный выше
    # commonInfo/href.
    etp = _child(common, "ETP")
    platform_code = _text(_child(etp, "code"))
    platform_name = _text(_child(etp, "name"))
    platform_url = _text(_child(etp, "url"))

    # Обеспечение исполнения контракта — customerRequirementInfo/
    # contractGuarantee/part (подтверждено реальным извещением, 2026-11-27):
    # это ПРОЦЕНТ от НМЦК, а не абсолютная сумма — считаем сумму сами
    # (nmck * part / 100), а не придумываем отдельное число. "Обеспечение
    # заявки" (applicationGuarantee или аналог) в реальном образце НЕ
    # нашлось вообще — честно не парсим его по догадке; для 44-ФЗ это может
    # означать, что для этой закупки оно просто не требуется.
    contract_guarantee = _child(customer_requirements, "contractGuarantee")
    contract_guarantee_percent_raw = _text(_child(contract_guarantee, "part"))

    data = {
        "purchase_number": purchase_number,
        "subject": subject,
        "href": href,
        "placing_way_code": placing_way_code,
        "customer_inn": customer_inn,
        "customer_kpp": customer_kpp,
        "customer_name": customer_name,
        "customer_full_name": customer_full_name,
        "customer_address": customer_address,
        "submission_start_date": submission_start_raw,
        "submission_end_date": submission_end_raw,
        "bidding_date": bidding_date_raw,
        "summarizing_date": summarizing_date_raw,
        "contact_person": contact_person,
        "contact_email": contact_email,
        "contact_phone": contact_phone,
        "publish_dt": publish_dt_raw,
        "nmck": nmck_raw,
        "currency": currency_code,
        "region": region,
        "procedure_type": procedure_type.value,
        "platform_code": platform_code,
        "platform_name": platform_name,
        "platform_url": platform_url,
        "contract_guarantee_percent": contract_guarantee_percent_raw,
        "__source_xml__": raw.decode("utf-8-sig", errors="replace"),
    }

    customer = None
    if customer_inn:
        customer = {
            "inn": customer_inn,
            "kpp": customer_kpp,
            "name": customer_name,
            "full_name": customer_full_name,
            "region": region,
        }

    documents = _parse_attachments(notice)
    lots = _parse_purchase_objects(notification_info)

    return RawTenderCard(
        external_id=purchase_number,
        registry_number=purchase_number,
        data=data,
        fetched_at=datetime.now(timezone.utc),
        customer=customer,
        documents=documents,
        lots=lots,
    )


def _parse_purchase_objects(notification_info: ET.Element | None) -> list[dict]:
    """
    Позиции закупки — notificationInfo/purchaseObjectsInfo/
    notDrugPurchaseObjectsInfo/purchaseObject (подтверждено реальным
    извещением, 2026-11-27). У 44-ФЗ-аукционов это не "лоты" в смысле
    223-ФЗ, а построчные позиции одной закупки (товар/услуга), поэтому
    "№" тут — просто порядковый номер позиции, а не поле из источника.

    Сознательно НЕ разбирается: drugPurchaseObjectsInfo (отдельная ветка для
    лекарственных препаратов — другая структура, реального образца под рукой
    не было, расширять по догадке не стали).
    """
    objects_info = _child(notification_info, "purchaseObjectsInfo", "notDrugPurchaseObjectsInfo")
    if objects_info is None:
        return []

    lots: list[dict] = []
    for idx, purchase_object in enumerate(objects_info, start=1):
        if _local(purchase_object.tag) != "purchaseObject":
            continue
        ktru = _child(purchase_object, "KTRU")
        okpd2_elem = _child(ktru, "OKPD2") if ktru is not None else None
        if okpd2_elem is None:
            okpd2_elem = _child(purchase_object, "OKPD2")

        quantity_raw = _text(_child(purchase_object, "quantity", "value"))
        sum_raw = _text(_child(purchase_object, "sum"))

        lots.append(
            {
                "lot_number": str(idx),
                "subject": _text(_child(purchase_object, "name")) or "",
                "procurement_category": _classify_procurement_category(_text(_child(purchase_object, "name"))),
                "okpd2": _text(_child(okpd2_elem, "OKPDCode")) if okpd2_elem is not None else None,
                "ktru": _text(_child(ktru, "code")) if ktru is not None else None,
                "quantity": float(quantity_raw) if quantity_raw else None,
                "unit": _text(_child(purchase_object, "OKEI", "nationalCode")),
                "nmck": float(sum_raw) if sum_raw else None,
            }
        )
    return lots


def _parse_attachments(notice: ET.Element) -> list[dict]:
    """
    attachmentsInfo — прямой потомок корня извещения (сосед commonInfo,
    purchaseResponsibleInfo, printFormInfo), а не вложен внутрь
    notificationInfo — проверено на реальном XML (2026-11-18). Каждый
    attachmentInfo — одно приложенное СНОСКА: техзадание, проект контракта,
    НМЦК-расчёт и т.п.; url — прямая ссылка на файл в filestore (не архив).
    cryptoSigns (электронная подпись файла) сознательно игнорируется — не
    нужна для OCR/полнотекстового поиска.
    """
    documents: list[dict] = []
    attachments_info = _child(notice, "attachmentsInfo")
    if attachments_info is None:
        return documents
    for attachment in attachments_info:
        if _local(attachment.tag) != "attachmentInfo":
            continue
        file_name = _text(_child(attachment, "fileName"))
        url = _text(_child(attachment, "url"))
        if not file_name or not url:
            continue
        file_size_raw = _text(_child(attachment, "fileSize"))
        doc_kind = _child(attachment, "docKindInfo")
        documents.append(
            {
                "file_name": file_name,
                "url": url,
                "file_size": int(file_size_raw) if file_size_raw and file_size_raw.isdigit() else None,
                "doc_description": _text(_child(attachment, "docDescription")),
                "doc_date": _text(_child(attachment, "docDate")),
                "doc_kind_code": _text(_child(doc_kind, "code")),
                "doc_kind_name": _text(_child(doc_kind, "name")),
            }
        )
    return documents


def _parse_protocol_xml(raw: bytes, source_document_type: str | None = None) -> dict:
    """Разбирает общую часть протоколов 44-ФЗ и детальные поля итогового протокола ЭА."""
    root = ET.fromstring(raw)
    notice = next((c for c in root if _local(c.tag).startswith("epProtocol")), None)
    if notice is None:
        raise ConnectorError("В XML протокола не найден корневой элемент epProtocol*")

    root_type = _local(notice.tag)
    source_type = source_document_type or root_type
    final_types = {
        "epProtocolEF2020Final", "epProtocolEF2020FinalPart",
        "epProtocolEOK3", "epProtocolEOK2020FinalPart",
        "epProtocolEZK2", "epProtocolEZK2020FinalPart", "epProtocolEZP2",
        "epProtocolEZT2020FinalPart",
    }
    is_final = source_type in final_types or root_type in final_types
    if "evasion" in source_type.lower() or "deviation" in source_type.lower():
        protocol_type = "evasion"
    elif "cancel" in source_type.lower():
        protocol_type = "cancellation"
    else:
        protocol_type = "final" if is_final else "intermediate"

    common_info = _child(notice, "commonInfo")
    purchase_number = (
        _text(_child(common_info, "purchaseNumber"))
        or _descendant_text(notice, {"purchaseNumber"})
    )
    if not purchase_number:
        raise ConnectorError(f"В протоколе {source_type} отсутствует purchaseNumber")
    doc_number = (
        _text(_child(common_info, "docNumber"))
        or _descendant_text(notice, {"docNumber", "protocolNumber"})
    )
    procedure_date_raw = _text(_child(common_info, "procedureDT"))
    protocol_date_raw = (
        _text(_child(common_info, "publishDTInEIS"))
        or _descendant_text(notice, {"publishDTInEIS", "publishDateTime", "publicationDateTime"})
        or procedure_date_raw
    )

    protocol_info = _child(notice, "protocolInfo")
    commission_members: list[dict] = []
    commission_info = _child(protocol_info, "commissionInfo")
    members_block = _child(commission_info, "commissionMembers")
    if members_block is not None:
        for member in members_block:
            if _local(member.tag) != "commissionMember":
                continue
            name_info = _child(member, "nameInfo")
            role = _child(member, "role")
            commission_members.append({
                "last_name": _text(_child(name_info, "lastName")),
                "first_name": _text(_child(name_info, "firstName")),
                "middle_name": _text(_child(name_info, "middleName")),
                "role_name": _text(_child(role, "name")),
                "role_code": _text(_child(role, "code")),
            })

    applications_info = _child(protocol_info, "applicationsInfo")
    best_price: float | None = None
    best_rating: int | None = None
    participants_count = 0
    applications: list[dict] = []
    if applications_info is not None:
        for app_info in applications_info:
            if _local(app_info.tag) != "applicationInfo":
                continue
            common = _child(app_info, "commonInfo")
            app_number = _text(_child(common, "appNumber"))
            app_dt = _text(_child(common, "appDT"))
            admission_by_member: list[dict] = []
            results_info = _child(common, "admissionResultsInfo")
            if results_info is not None:
                for result_info in results_info:
                    if _local(result_info.tag) != "admissionResultInfo":
                        continue
                    member_info = _child(result_info, "commissionMemberInfo")
                    name_info = _child(member_info, "nameInfo")
                    admission_by_member.append({
                        "member_number": _text(_child(member_info, "memberNumber")),
                        "last_name": _text(_child(name_info, "lastName")),
                        "admitted": _text(_child(result_info, "admitted")),
                    })

            admitted_info = _child(app_info, "admittedInfo", "appAdmittedInfo")
            admitted = _text(_child(admitted_info, "admitted")) if admitted_info is not None else None
            rating_raw = _text(_child(admitted_info, "appRating")) if admitted_info is not None else None
            price_raw = _text(_child(app_info, "finalPrice"))
            try:
                rating = int(rating_raw) if rating_raw else None
            except ValueError:
                rating = None
            try:
                price = float(price_raw) if price_raw else None
            except ValueError:
                price = None

            applications.append({
                "app_number": app_number,
                "app_date": app_dt,
                "final_price": price,
                "rating": rating,
                "admitted": admitted == "true",
                "admission_by_member": admission_by_member,
            })
            if is_final:
                # participants_count — все поданные заявки; допуск влияет
                # только на выбор победителя, но не уменьшает число участников.
                participants_count += 1
                if admitted == "true" and rating is not None and (
                    best_rating is None or rating < best_rating
                ):
                    best_rating = rating
                    best_price = price

    header = _child(root, "header") or _child(notice, "header")
    source_guid = _descendant_text(header, {"guid", "documentGuid", "documentGuidEIS"})
    return {
        "purchase_number": purchase_number,
        "protocol_number": doc_number,
        "protocol_date": protocol_date_raw,
        "procedure_date": procedure_date_raw,
        "protocol_type": protocol_type,
        "is_final": is_final,
        "source_document_type": source_type,
        "source_document_guid": source_guid,
        "source_type_code": root_type,
        "source_type_name": source_type,
        "final_price": best_price,
        "participants_count": participants_count or None,
        "commission_members": commission_members,
        "applications": applications,
        "attachments": [],
        "raw_data": {
            **_xml_element_to_dict(notice),
            "__source_xml__": raw.decode("utf-8-sig", errors="replace"),
        },
    }


class EisConnector(BaseConnector):
    code = "eis"
    name = "ЕИС (zakupki.gov.ru)"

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
                "EIS_TOKEN не задан — получите токен на "
                "pmd.zakupki.gov.ru/pmd/lk/token и пропишите в backend/.env"
            )
        if not self._regions():
            raise ConnectorUnavailableError(
                "Не задан EIS_ORG_REGION или EIS_ORG_REGIONS — укажите коды регионов по КЛАДР"
            )

    async def check_health(self) -> None:
        self._require_config()
        exact_date = self._default_exact_date()
        for region in self._regions():
            await self._fetch_archive_urls(
                exact_date=exact_date,
                document_type44=self.settings.eis_document_types44[0],
                region=region,
            )

    async def list_tenders(self, *, since: datetime | None = None) -> list[RawTenderRef]:
        self._require_config()
        self.last_sync_errors = []
        exact_date = self._exact_date_for(since)

        document_types = self.settings.eis_document_types44 or [self.settings.eis_document_type44]
        archive_urls: list[str] = []
        errors: list[str] = []
        successful_types = 0
        for region in self._regions():
            for document_type in document_types:
                try:
                    archive_urls.extend(
                        await self._fetch_archive_urls(
                            exact_date=exact_date,
                            document_type44=document_type,
                            region=region,
                        )
                    )
                    successful_types += 1
                except ConnectorError as exc:
                    errors.append(f"регион {region}, {document_type}: {exc}")
                    logger.warning(
                        "[eis] не удалось получить тип документа %s для региона %s: %s",
                        document_type, region, exc,
                    )

        # Если все типы завершились ошибкой — это недоступность источника,
        # а не успешная пустая выдача. Если хотя бы один тип отработал,
        # продолжаем с доступными архивами.
        archive_urls = list(dict.fromkeys(archive_urls))
        if errors:
            # Возвращаем успешно загруженные типы, но оставляем дату
            # незавершённой в sync.py: она будет повторно обработана целиком.
            self.last_sync_errors.extend(errors)
            logger.warning(
                "[eis] частичная загрузка извещений 44-ФЗ за %s: %s",
                exact_date, "; ".join(errors),
            )

        cards_by_id: dict[str, RawTenderCard] = {}
        self._card_cache.clear()
        for url in archive_urls:
            try:
                cards = await self._download_and_parse_archive(url)
            except (EisClientError, zipfile.BadZipFile) as exc:
                message = f"Не удалось скачать/разобрать архив извещений 44-ФЗ {url}: {exc}"
                self.last_sync_errors.append(message)
                logger.error("[eis] %s", message)
                continue
            for card in cards:
                # Один номер извещения может попасть в архивы разных типов
                # при повторной публикации. Не отдаём дубли в общий sync.
                cards_by_id.setdefault(card.external_id, card)

        for external_id, card in cards_by_id.items():
            self._card_cache[external_id] = card

        return [
            RawTenderRef(
                external_id=card.external_id,
                registry_number=card.registry_number,
                title=(card.data.get("subject") or "")[:1024] or card.external_id,
                source_url=card.data.get("href"),
                raw_payload=card.data,
            )
            for card in cards_by_id.values()
        ]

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

        nmck = None
        if data.get("nmck"):
            try:
                nmck = float(data["nmck"])
            except ValueError:
                nmck = None

        publish_dt = _parse_dt(data.get("publish_dt"))
        procedure_type = (
            ProcedureType(data.get("procedure_type")) if data.get("procedure_type") else ProcedureType.OTHER
        )
        submission_end_date, submission_end_date_has_time = _parse_date_with_time_flag(data.get("submission_end_date"))

        # Дата проведения процедуры (аукцион/рассмотрение) — biddingDate.
        # Реальный источник почти всегда даёт только дату, без времени (см.
        # _parse_date_with_time_flag). Раньше код дорисовывал фиктичные 00:00
        # и показывал их как настоящее время торгов — реальный баг (п.6
        # правок пользователя). Теперь: если источник дал явное время —
        # используем его; если нет и это электронный аукцион 44-ФЗ — считаем
        # по задокументированному правилу "торги через 2 часа после окончания
        # подачи заявок" (это правило, а не выдумка); иначе — честно только
        # дата, has_time=False, без фиктивного времени.
        procedure_date, procedure_date_has_time = _parse_date_with_time_flag(data.get("bidding_date"))
        # Для электронного аукциона 44-ФЗ ЕИС может передать дату торгов
        # без времени, но время окончания подачи заявок — с точностью до
        # минуты. В таком случае применяем правило из правок: процедура
        # начинается через 2 часа после окончания подачи заявок. Сверяем
        # рассчитанный день с biddingDate, чтобы не подменить явную дату
        # источника противоречащим ей расчётным значением.
        if (
            procedure_date is not None
            and not procedure_date_has_time
            and procedure_type == ProcedureType.ELECTRONIC_AUCTION
            and submission_end_date is not None
            and submission_end_date_has_time
        ):
            calculated_procedure_date = submission_end_date + timedelta(hours=2)
            if calculated_procedure_date.date() == procedure_date.date():
                procedure_date = calculated_procedure_date
                procedure_date_has_time = True
        # Дата подведения итогов — summarizingDate. Для неё в правках
        # пользователя (и в реальных данных) нет аналогичного правила
        # вычисления времени — честно оставляем has_time=False, когда
        # источник не дал время.
        results_date, results_date_has_time = _parse_date_with_time_flag(data.get("summarizing_date"))

        # Обеспечение исполнения контракта — contractGuarantee/part — ПРОЦЕНТ
        # от НМЦК (подтверждено реальным извещением, 2026-11-27); считаем
        # сумму сами, а не придумываем отдельное число. "Обеспечение заявки"
        # в реальном образце не найдено вообще — честно оставляем None, а не
        # копируем значение обеспечения исполнения контракта.
        contract_security_amount = None
        contract_security_percent = None
        contract_security_required = None
        guarantee_percent_raw = data.get("contract_guarantee_percent")
        if guarantee_percent_raw not in (None, ""):
            try:
                guarantee_percent = float(guarantee_percent_raw)
                contract_security_percent = guarantee_percent
                contract_security_required = guarantee_percent > 0
                if nmck is not None:
                    contract_security_amount = round(nmck * guarantee_percent / 100, 2)
            except ValueError:
                contract_security_required = None

        return {
            "title": (data.get("subject") or card.external_id)[:1024],
            "subject": data.get("subject") or "",
            "procurement_category": _classify_procurement_category(data.get("subject")),
            "procurement_direction": _classify_procurement_direction(data.get("subject")),
            "law": TenderLaw.FZ_44,
            "procedure_type": procedure_type,
            "status": TenderStatus.PUBLISHED,
            "nmck": nmck,
            "currency": data.get("currency") or "RUB",
            "region": data.get("region"),
            "publish_date": publish_dt.date() if publish_dt else None,
            # Реальный баг (2026-11-25): startDT (дата начала подачи заявок) не
            # разбирался вообще — поле всегда оставалось NULL.
            "submission_start_date": _parse_date_with_time_flag(data.get("submission_start_date"))[0],
        "submission_start_date_has_time": _parse_date_with_time_flag(data.get("submission_start_date"))[1],
            "submission_end_date": submission_end_date,
            "submission_end_date_has_time": submission_end_date_has_time,
            "procedure_date": procedure_date,
            "procedure_date_has_time": procedure_date_has_time,
            "results_date": results_date,
            "results_date_has_time": results_date_has_time,
            "contact_person": data.get("contact_person"),
            "contact_email": data.get("contact_email"),
            "contact_phone": data.get("contact_phone"),
            "source_url": data.get("href"),
            "platform_code": data.get("platform_code"),
            "platform_name": data.get("platform_name"),
            "platform_url": data.get("platform_url"),
            "bid_security_amount": None,
            "contract_security_amount": contract_security_amount,
            "contract_security_percent": contract_security_percent,
        }

    async def fetch_protocols(self, *, since: datetime | None = None) -> list[dict]:
        """Загружает публичные промежуточные и итоговые протоколы 44-ФЗ."""
        self._require_config()
        self.last_protocol_errors = []
        self.last_protocol_type_stats = {}
        exact_date = self._exact_date_for(since)
        document_types = self.settings.eis_document_types44_protocols
        protocols: list[dict] = []

        for region in self._regions():
            for document_type in document_types:
                stat = self.last_protocol_type_stats.setdefault(document_type, {"requests_ok": 0, "archives": 0, "xml_parsed": 0, "errors": 0})
                try:
                    archive_urls = await self._fetch_archive_urls(
                        exact_date=exact_date, document_type44=document_type, region=region
                    )
                    stat["requests_ok"] += 1
                    stat["archives"] += len(archive_urls)
                except ConnectorError as exc:
                    stat["errors"] += 1
                    self.last_protocol_errors.append(f"регион {region}, {document_type}: {exc}")
                    logger.warning(
                        "[eis] не удалось получить тип протокола %s для региона %s за %s: %s",
                        document_type, region, exact_date, exc,
                    )
                    continue

                for url in archive_urls:
                    try:
                        response = await self.client.download(url)
                    except EisClientError as exc:
                        stat["errors"] += 1
                        self.last_protocol_errors.append(f"{region}/{document_type} {url}: {exc}")
                        logger.error("[eis] не удалось скачать архив протоколов %s: %s", url, exc)
                        continue
                    if response.status_code != 200:
                        stat["errors"] += 1
                        self.last_protocol_errors.append(
                            f"{region}/{document_type} {url}: HTTP {response.status_code}"
                        )
                        logger.error(
                            "[eis] скачивание архива протоколов вернуло HTTP %s", response.status_code
                        )
                        continue
                    try:
                        with zipfile.ZipFile(io.BytesIO(response.body)) as zf:
                            for name in zf.namelist():
                                if not name.lower().endswith(".xml"):
                                    continue
                                try:
                                    protocol = _parse_protocol_xml(
                                        zf.read(name), source_document_type=document_type
                                    )
                                    protocol["file_url"] = url
                                    protocols.append(protocol)
                                    stat["xml_parsed"] += 1
                                except (ConnectorError, ET.ParseError) as exc:
                                    stat["errors"] += 1
                                    self.last_protocol_errors.append(f"{document_type}/{name}: {exc}")
                                    logger.error(
                                        "[eis] не удалось разобрать протокол %s: %s", name, exc
                                    )
                    except zipfile.BadZipFile:
                        stat["errors"] += 1
                        self.last_protocol_errors.append(f"{document_type} {url}: повреждённый ZIP")
                        logger.error(
                            "[eis] сервер вернул повреждённый ZIP-архив протоколов: %s", url
                        )

        if self.last_protocol_errors:
            logger.warning(
                "[eis] неполная загрузка протоколов за %s: успешно получено %d; ошибок %d",
                exact_date, len(protocols), len(self.last_protocol_errors),
            )
        return protocols

    def _default_exact_date(self) -> str:
        return self._exact_date_for(None)

    def _exact_date_for(self, since: datetime | None) -> str:
        day = (since or (datetime.now(timezone.utc) - timedelta(days=1))).date()
        # ЕИС ожидает дату со смещением часового пояса в самой строке
        # (например "2026-11-17+04:00"), а не отдельным полем offset.
        return f"{day.isoformat()}+03:00"

    async def _fetch_archive_urls(
        self, *, exact_date: str, document_type44: str | None = None, region: str | None = None
    ) -> list[str]:
        envelope = _build_get_docs_by_org_region_envelope(
            token=self.settings.eis_token,
            region=region or self._regions()[0],
            subsystem_type=self.settings.eis_subsystem_type,
            document_type44=document_type44 or self.settings.eis_document_type44,
            exact_date=exact_date,
        )
        try:
            response = await self.client.get_docs_ip(envelope)
        except EisClientError as exc:
            # Ошибка транспорта должна пройти через контракт ConnectorError:
            # sync_source отметит источник недоступным, а не уронит Celery-задачу.
            raise ConnectorUnavailableError(f"Не удалось обратиться к интеграционному шлюзу ЕИС: {exc}") from exc

        if response.status_code != 200:
            raise ConnectorUnavailableError(
                f"ЕИС вернула HTTP {response.status_code}: {response.body[:500]}"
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
            return []

        data_info = _child(resp_elem, "dataInfo")
        urls = [_text(c) for c in (data_info or []) if _local(c.tag) == "archiveUrl"]
        return [u for u in urls if u]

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
                    cards.append(_parse_notification_xml(raw))
                except ConnectorError as exc:
                    logger.warning("[eis] пропущен файл %s в архиве: %s", name, exc)
        return cards
