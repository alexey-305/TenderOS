"""Официальный коннектор ЕИС для закупок по ПП РФ № 615.

Использует тот же GOST-TLS SOAP transport и EIS_TOKEN, что и 44-ФЗ.
Подсистема и коды документов подтверждены в nsiDocumentTypes ЕИС:
PPRF615 / pprf615NotificationEF, pprf615NotificationPO.
"""

from __future__ import annotations

import io
import logging
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from app.config import get_settings
from app.connectors.base import (
    BaseConnector,
    ConnectorError,
    ConnectorUnavailableError,
    RawTenderCard,
    RawTenderRef,
)
from app.connectors.eis import (
    _build_get_docs_by_org_region_envelope,
    _child,
    _classify_procurement_category,
    _classify_procurement_direction,
    _local,
    _parse_date_with_time_flag,
    _parse_dt,
    _text,
)
from app.models.enums import ProcedureType, TenderLaw, TenderStatus
from app.services.eis_client import EisClient, EisClientError

logger = logging.getLogger("connectors.eis615")


def _parse_float(value: str | None) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(str(value).replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return None


def _parse_615_notification_xml(raw: bytes) -> RawTenderCard:
    """Разбирает реальное XML-извещение pprf615NotificationEF/PO."""
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ConnectorError(f"Не удалось разобрать XML извещения ПП 615: {exc}") from exc

    notice = root if _local(root.tag).startswith("pprf615Notification") else next(
        (node for node in root.iter() if _local(node.tag).startswith("pprf615Notification")),
        None,
    )
    if notice is None:
        raise ConnectorError(f"Не найден корневой элемент pprf615Notification*: {_local(root.tag)}")

    common = _child(notice, "commonInfo")
    purchase_number = _text(_child(common, "purchaseNumber"))
    if not purchase_number:
        raise ConnectorError("В извещении ПП 615 отсутствует commonInfo/purchaseNumber")

    subject = _text(_child(common, "purchaseObjectInfo")) or ""
    source_url = _text(_child(common, "href"))
    publish_date_raw = _text(_child(common, "docPublishDate"))

    placing_way = _child(notice, "placingWayInfo")
    placing_way_code = _text(_child(placing_way, "code"))
    placing_way_name = _text(_child(placing_way, "name")) or ""
    if placing_way_code == "EA615" or "аукцион" in placing_way_name.casefold():
        procedure_type = ProcedureType.ELECTRONIC_AUCTION
    else:
        procedure_type = ProcedureType.OTHER

    responsible = _child(notice, "purchaseResponsibleInfo")
    responsible_org = _child(responsible, "responsibleOrgInfo")
    responsible_info = _child(responsible, "responsibleInfo")
    customer_inn = _text(_child(responsible_org, "INN"))
    customer_kpp = _text(_child(responsible_org, "KPP"))
    customer_name = (
        _text(_child(responsible_org, "shortName"))
        or _text(_child(responsible_org, "fullName"))
    )
    customer_full_name = _text(_child(responsible_org, "fullName"))
    customer_address = _text(_child(responsible_org, "postAddress"))
    customer_region = _text(_child(responsible_org, "region", "fullName"))

    contact_person_elem = _child(responsible_info, "contactPerson")
    contact_person = " ".join(
        value for value in (
            _text(_child(contact_person_elem, "lastName")),
            _text(_child(contact_person_elem, "firstName")),
            _text(_child(contact_person_elem, "middleName")),
        ) if value
    ) or None
    contact_email = _text(_child(responsible_info, "contactEMail"))
    contact_phone = _text(_child(responsible_info, "contactPhone"))

    notification_info = _child(notice, "notificationInfo")
    procedure_info = _child(notification_info, "procedureInfo")
    submission_end_raw = _text(_child(procedure_info, "collectingEndDate"))
    results_date_raw = _text(_child(procedure_info, "scoringDate"))
    procedure_date_raw = _text(_child(procedure_info, "biddingDate"))

    contract_condition = _child(notification_info, "contractCondition")
    max_price_info = _child(contract_condition, "maxPriceInfo")
    nmck_raw = _text(_child(max_price_info, "maxPrice"))
    bid_security_raw = _text(_child(max_price_info, "applicationGuarantee", "amount"))
    contract_security_raw = _text(_child(max_price_info, "contractGuarantee", "amount"))

    delivery_places = _child(contract_condition, "kladrPlacesInfo")
    delivery_place_nodes = [
        node for node in (delivery_places or [])
        if _local(node.tag) == "kladrPlace"
    ]
    delivery_addresses = [
        value for node in delivery_place_nodes
        if (value := _text(_child(node, "deliveryPlace")))
    ]
    delivery_regions = [
        value for node in delivery_place_nodes
        if (value := _text(_child(node, "kladr", "fullName")))
    ]
    delivery_address = "; ".join(dict.fromkeys(delivery_addresses)) or None
    delivery_region = "; ".join(dict.fromkeys(delivery_regions)) or None

    delivery_term = _text(_child(contract_condition, "deliveryTerm"))
    payment_terms = _text(_child(contract_condition, "deliveryConditions"))

    etp = _child(notification_info, "ETPInfo")
    platform_code = _text(_child(etp, "code"))
    platform_name = _text(_child(etp, "name"))
    platform_url = _text(_child(etp, "url"))

    purchase_subject = _text(_child(notification_info, "purchaseSubjectInfo", "name"))
    work_names: list[str] = []
    purchase_objects = _child(notification_info, "purchaseObjectsInfo")
    if purchase_objects is not None:
        for node in purchase_objects.iter():
            if _local(node.tag).startswith("serviceWorkKind"):
                name = _text(_child(node, "name"))
                if name and name not in work_names:
                    work_names.append(name)
    work_description = "; ".join(work_names) or purchase_subject
    lot_subject = subject or work_description or "Капитальный ремонт по ПП РФ № 615"

    documents: list[dict] = []
    attachments_info = _child(notice, "attachmentsInfo")
    if attachments_info is not None:
        for attachment in attachments_info:
            if _local(attachment.tag) != "attachmentInfo":
                continue
            file_name = _text(_child(attachment, "fileName"))
            url = _text(_child(attachment, "url"))
            content_uid = _text(_child(attachment, "publishedContentId"))
            if not any((file_name, url, content_uid)):
                continue
            documents.append({
                "file_name": file_name or "Документ закупки",
                "url": url,
                "content_uid": content_uid,
                "doc_description": _text(_child(attachment, "docDescription")),
                "doc_date": _text(_child(attachment, "docDate")),
                "file_size": None,
            })

    customer = None
    if customer_inn or customer_name:
        customer = {
            "inn": customer_inn,
            "kpp": customer_kpp,
            "name": customer_name,
            "full_name": customer_full_name,
            "address": customer_address,
            "region": customer_region,
        }

    data = {
        "purchase_number": purchase_number,
        "subject": subject or lot_subject,
        "source_url": source_url,
        "publish_date_raw": publish_date_raw,
        "submission_end_date_raw": submission_end_raw,
        "procedure_date_raw": procedure_date_raw,
        "results_date_raw": results_date_raw,
        "placing_way_code": placing_way_code,
        "placing_way_name": placing_way_name,
        "procedure_type": procedure_type.value,
        "nmck_raw": nmck_raw,
        "currency": _text(_child(max_price_info, "currency", "code")) or "RUB",
        "customer_inn": customer_inn,
        "customer_kpp": customer_kpp,
        "customer_name": customer_name,
        "customer_full_name": customer_full_name,
        "customer_address": customer_address,
        "customer_region": customer_region,
        "region": customer_region,
        "delivery_address": delivery_address,
        "delivery_region": delivery_region,
        "delivery_term": delivery_term,
        "payment_terms": payment_terms,
        "bid_security_raw": bid_security_raw,
        "contract_security_raw": contract_security_raw,
        "contact_person": contact_person,
        "contact_email": contact_email,
        "contact_phone": contact_phone,
        "platform_code": platform_code,
        "platform_name": platform_name,
        "platform_url": platform_url,
        "purchase_subject": purchase_subject,
        "work_description": work_description,
    }

    nmck = _parse_float(nmck_raw)
    lots = [{
        "lot_number": "1",
        "subject": lot_subject,
        "nmck": nmck,
        "okpd2": None,
        "ktru": None,
        "quantity": None,
        "unit": None,
        "procurement_category": _classify_procurement_category(lot_subject),
    }]

    return RawTenderCard(
        external_id=purchase_number,
        registry_number=purchase_number,
        data=data,
        fetched_at=datetime.now(timezone.utc),
        documents=documents,
        lots=lots,
        customer=customer,
    )


class Eis615Connector(BaseConnector):
    code = "eis615"
    name = "ЕИС — закупки по ПП РФ № 615"

    def __init__(self) -> None:
        self.settings = get_settings()
        self.client = EisClient()
        self._card_cache: dict[str, RawTenderCard] = {}

    def _require_config(self) -> None:
        if not self.settings.eis_token:
            raise ConnectorUnavailableError("EIS_TOKEN не задан — используется тот же токен ЕИС, что для 44-ФЗ и 223-ФЗ")
        if not self.settings.eis_org_region:
            raise ConnectorUnavailableError("EIS_ORG_REGION не задан в backend/.env")

    def _exact_date_for(self, since: datetime | None) -> str:
        day = (since or (datetime.now(timezone.utc) - timedelta(days=1))).date()
        return f"{day.isoformat()}+03:00"

    async def _fetch_archive_urls(self, exact_date: str) -> list[str]:
        urls: list[str] = []
        errors: list[str] = []
        successful_types = 0
        for document_type in self.settings.eis_document_types_615:
            envelope = _build_get_docs_by_org_region_envelope(
                token=self.settings.eis_token,
                region=self.settings.eis_org_region,
                subsystem_type=self.settings.eis_subsystem_type_615,
                document_type44=document_type,
                exact_date=exact_date,
            )
            try:
                response = await self.client.get_docs_ip(envelope)
                if response.status_code != 200:
                    raise ConnectorUnavailableError(
                        f"ЕИС вернула HTTP {response.status_code} для {document_type}: {response.body[:500]}"
                    )
                root = ET.fromstring(response.body)
                body = _child(root, "Body") or root
                response_node = next(
                    (node for node in body if _local(node.tag).endswith("getDocsByOrgRegionResponse")),
                    None,
                )
                if response_node is None:
                    raise ConnectorError(f"Неожиданный формат ответа ЕИС для {document_type}")
                error_info = _child(response_node, "dataInfo", "errorInfo")
                if error_info is not None:
                    raise ConnectorUnavailableError(
                        f"ЕИС вернула ошибку {_text(_child(error_info, 'code'))}: "
                        f"{_text(_child(error_info, 'message'))}"
                    )
                successful_types += 1
                data_info = _child(response_node, "dataInfo")
                urls.extend(
                    value for node in (data_info or [])
                    if _local(node.tag) == "archiveUrl"
                    if (value := _text(node))
                )
            except (ConnectorError, EisClientError, ET.ParseError) as exc:
                errors.append(f"{document_type}: {exc}")
                logger.warning("[eis615] не удалось получить документы типа %s: %s", document_type, exc)

        if successful_types == 0 and errors:
            raise ConnectorUnavailableError("; ".join(errors))
        return list(dict.fromkeys(urls))

    async def check_health(self) -> None:
        self._require_config()
        await self._fetch_archive_urls(self._exact_date_for(None))

    async def list_tenders(self, *, since: datetime | None = None) -> list[RawTenderRef]:
        self._require_config()
        archive_urls = await self._fetch_archive_urls(self._exact_date_for(since))
        self._card_cache.clear()
        refs: list[RawTenderRef] = []
        for url in archive_urls:
            try:
                response = await self.client.download(url)
                if response.status_code != 200:
                    logger.error("[eis615] архив %s вернул HTTP %s", url, response.status_code)
                    continue
                with zipfile.ZipFile(io.BytesIO(response.body)) as archive:
                    for name in archive.namelist():
                        if not name.lower().endswith(".xml"):
                            continue
                        try:
                            card = _parse_615_notification_xml(archive.read(name))
                        except ConnectorError as exc:
                            logger.warning("[eis615] пропущен файл %s: %s", name, exc)
                            continue
                        self._card_cache[card.external_id] = card
                        refs.append(RawTenderRef(
                            external_id=card.external_id,
                            registry_number=card.registry_number,
                            title=(card.data.get("subject") or card.external_id)[:1024],
                            source_url=card.data.get("source_url"),
                            raw_payload=card.data,
                        ))
            except (EisClientError, zipfile.BadZipFile) as exc:
                logger.error("[eis615] не удалось скачать/разобрать архив %s: %s", url, exc)
        return refs

    async def get_tender_card(self, external_id: str) -> RawTenderCard:
        card = self._card_cache.get(external_id)
        if card is None:
            raise ConnectorUnavailableError(
                f"Карточка {external_id} отсутствует в кэше текущей синхронизации ЕИС ПП 615"
            )
        return card

    def extract_tender_defaults(self, card: RawTenderCard) -> dict:
        data = card.data
        nmck = _parse_float(data.get("nmck_raw"))
        publish_dt = _parse_dt(data.get("publish_date_raw"))
        submission_end, submission_end_has_time = _parse_date_with_time_flag(data.get("submission_end_date_raw"))
        procedure_date, procedure_date_has_time = _parse_date_with_time_flag(data.get("procedure_date_raw"))
        results_date, results_date_has_time = _parse_date_with_time_flag(data.get("results_date_raw"))
        bid_security = _parse_float(data.get("bid_security_raw"))
        contract_security = _parse_float(data.get("contract_security_raw"))
        subject = data.get("subject") or card.external_id

        return {
            "title": subject[:1024],
            "subject": subject,
            "procurement_category": _classify_procurement_category(subject),
            "procurement_direction": _classify_procurement_direction(subject),
            "law": TenderLaw.PP_615,
            "procedure_type": ProcedureType(data.get("procedure_type") or ProcedureType.OTHER.value),
            "status": TenderStatus.PUBLISHED,
            "nmck": nmck,
            "currency": data.get("currency") or "RUB",
            "publish_date": publish_dt.date() if publish_dt else None,
            "submission_end_date": submission_end,
            "submission_end_date_has_time": submission_end_has_time,
            "procedure_date": procedure_date,
            "procedure_date_has_time": procedure_date_has_time,
            "results_date": results_date,
            "results_date_has_time": results_date_has_time,
            "region": data.get("region"),
            "delivery_address": data.get("delivery_address"),
            "delivery_region": data.get("delivery_region"),
            "payment_terms": data.get("payment_terms"),
            "bid_security_amount": bid_security,
            "bid_security_required": bid_security > 0 if bid_security is not None else None,
            "contract_security_amount": contract_security,
            "contract_security_required": contract_security > 0 if contract_security is not None else None,
            "contact_person": data.get("contact_person"),
            "contact_email": data.get("contact_email"),
            "contact_phone": data.get("contact_phone"),
            "source_url": data.get("source_url"),
            "platform_code": data.get("platform_code"),
            "platform_name": data.get("platform_name"),
            "platform_url": data.get("platform_url"),
        }
