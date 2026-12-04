"""Реальные структуры публичных протоколов ЕИС 223-ФЗ (TFF-16.2)."""

from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
from sqlalchemy import select

from app.connectors.eis223 import _parse_223_protocol_xml, _xml_to_json
from app.models import (
    Organization,
    ParticipantResult,
    Tender,
    TenderChange,
    TenderDocument,
    TenderLaw,
    TenderParticipant,
    TenderProtocol,
    TenderLot,
)
from app.services.dedup import apply_protocol, _sync_lots


FINAL_PROTOCOL = """<?xml version="1.0" encoding="UTF-8"?>
<ns2:purchaseProtocol xmlns="http://zakupki.gov.ru/223fz/types/1"
 xmlns:ns2="http://zakupki.gov.ru/223fz/purchase/1">
  <header><guid>header-guid-1</guid><createDateTime>2026-10-27T13:47:35</createDateTime></header>
  <ns2:body><ns2:item><ns2:purchaseProtocolData>
    <ns2:guid>data-guid-1</ns2:guid>
    <ns2:purchaseInfo>
      <purchaseNoticeNumber>32616511806</purchaseNoticeNumber>
      <name>Поставка комплектующих</name>
    </ns2:purchaseInfo>
    <ns2:registrationNumber>32616511806-01</ns2:registrationNumber>
    <ns2:customer><mainInfo><timeZone><offset>1</offset></timeZone></mainInfo></ns2:customer>
    <ns2:publicationDateTime>2026-10-27T13:50:34</ns2:publicationDateTime>
    <ns2:procedureDate>2026-10-27T12:45:00</ns2:procedureDate>
    <ns2:attachments><document>
      <fileName>Протокол.pdf</fileName><description>Итоговый протокол</description>
      <url>https://zakupki.gov.ru/file.pdf</url><contentUid>file-uid</contentUid>
    </document></ns2:attachments>
    <ns2:type>250385</ns2:type>
    <ns2:typeName>Итоговый протокол</ns2:typeName>
    <ns2:lotApplicationsList><ns2:protocolLotApplications>
      <ns2:lot>
        <ns2:guid>lot-guid</ns2:guid><ns2:ordinalNumber>1</ns2:ordinalNumber>
        <ns2:subject>Поставка комплектующих</ns2:subject><ns2:initialSum>100</ns2:initialSum>
        <ns2:currency><code>RUB</code></ns2:currency>
      </ns2:lot>
      <ns2:application>
        <ns2:applicationDate>2026-10-27T12:45:00</ns2:applicationDate>
        <ns2:applicationNumber>1</ns2:applicationNumber>
        <ns2:supplierInfo><ns2:name>ООО Поставщик</ns2:name><ns2:inn>6450000000</ns2:inn></ns2:supplierInfo>
        <ns2:price>80</ns2:price><ns2:accepted>T</ns2:accepted>
        <ns2:considerationResultInfo><ns2:accepted>T</ns2:accepted></ns2:considerationResultInfo>
        <ns2:winnerIndication>true</ns2:winnerIndication><ns2:rating>1</ns2:rating>
      </ns2:application>
      <ns2:application>
        <ns2:applicationDate>2026-10-27T12:46:00</ns2:applicationDate>
        <ns2:applicationNumber>2</ns2:applicationNumber>
        <ns2:price>90</ns2:price><ns2:accepted>N</ns2:accepted>
        <ns2:considerationResultInfo><ns2:accepted>N</ns2:accepted></ns2:considerationResultInfo>
        <ns2:rating>2</ns2:rating>
      </ns2:application>
    </ns2:protocolLotApplications></ns2:lotApplicationsList>
  </ns2:purchaseProtocolData></ns2:item></ns2:body>
</ns2:purchaseProtocol>
""".encode("utf-8")


PAEP_PROTOCOL = """<?xml version="1.0" encoding="UTF-8"?>
<ns2:purchaseProtocolPAEP xmlns="http://zakupki.gov.ru/223fz/types/1"
 xmlns:ns2="http://zakupki.gov.ru/223fz/purchase/1">
  <header><guid>paep-guid</guid></header>
  <ns2:body><ns2:item><ns2:purchaseProtocolPAEPData>
    <ns2:purchaseInfo><purchaseNoticeNumber>32616495567</purchaseNoticeNumber></ns2:purchaseInfo>
    <ns2:registrationNumber>32616495567-01</ns2:registrationNumber>
    <ns2:publicationDateTime>2026-10-26T12:39:45</ns2:publicationDateTime>
    <ns2:lotApplicationsList><ns2:protocolLotApplications>
      <ns2:ordinalNumber>1</ns2:ordinalNumber><ns2:subject>ГСМ</ns2:subject>
      <ns2:initialSum>562041</ns2:initialSum><ns2:currency><code>RUB</code></ns2:currency>
      <ns2:application><ns2:applicationNumber>1</ns2:applicationNumber>
        <ns2:lastPrice>562041</ns2:lastPrice>
        <ns2:commodityAmount>6340 литров</ns2:commodityAmount>
        <ns2:contractExecutionTerm>3 рабочих дня</ns2:contractExecutionTerm>
      </ns2:application>
    </ns2:protocolLotApplications></ns2:lotApplicationsList>
  </ns2:purchaseProtocolPAEPData></ns2:item></ns2:body>
</ns2:purchaseProtocolPAEP>
""".encode("utf-8")


CANCELLATION = """<?xml version="1.0" encoding="UTF-8"?>
<ns2:protocolCancellation xmlns="http://zakupki.gov.ru/223fz/types/1"
 xmlns:ns2="http://zakupki.gov.ru/223fz/purchase/1">
  <header><guid>cancel-guid</guid></header>
  <ns2:body><ns2:item><ns2:protocolCancellationData>
    <ns2:purchaseInfo><purchaseNoticeNumber>32616510615</purchaseNoticeNumber></ns2:purchaseInfo>
    <ns2:publicationDateTime>2026-10-27T11:10:42</ns2:publicationDateTime>
    <ns2:protocolInfo>
      <ns2:registrationNumber>32616510615-01</ns2:registrationNumber>
      <ns2:typeName>Итоговый протокол</ns2:typeName>
    </ns2:protocolInfo>
    <ns2:cancellationDate>2026-10-27T00:00:00</ns2:cancellationDate>
    <ns2:cancellationReason>Техническая ошибка</ns2:cancellationReason>
  </ns2:protocolCancellationData></ns2:item></ns2:body>
</ns2:protocolCancellation>
""".encode("utf-8")


def test_parse_223_final_protocol_extracts_result_supplier_and_attachment():
    result = _parse_223_protocol_xml(FINAL_PROTOCOL, source_document_type="purchaseProtocol")

    assert result["purchase_number"] == "32616511806"
    assert result["protocol_number"] == "32616511806-01"
    assert result["protocol_type"] == "final"
    assert result["source_type_code"] == "250385"
    assert result["source_document_type"] == "purchaseProtocol"
    assert result["source_document_guid"] == "header-guid-1"
    assert result["final_price"] == 80
    assert result["participants_count"] is None
    assert result["applications"][0]["supplier"]["name"] == "ООО Поставщик"
    assert result["applications"][0]["supplier"]["inn"] == "6450000000"
    assert result["applications"][0]["admitted"] is True
    assert result["applications"][1]["admitted"] is False
    assert result["attachments"][0]["url"] == "https://zakupki.gov.ru/file.pdf"
    assert result["lots"][0]["subject"] == "Поставка комплектующих"
    assert result["protocol_date"].endswith("+04:00")
    assert result["procedure_date"].endswith("+04:00")


def test_parse_223_paep_protocol_supports_flat_lot_and_last_price():
    result = _parse_223_protocol_xml(PAEP_PROTOCOL, source_document_type="purchaseProtocolPAEP")

    assert result["purchase_number"] == "32616495567"
    assert result["protocol_type"] == "paep"
    assert result["lots"][0]["subject"] == "ГСМ"
    assert result["applications"][0]["last_price"] == 562041
    assert result["applications"][0]["raw_data"]["commodityAmount"] == "6340 литров"
    assert result["final_price"] is None


def test_parse_223_protocol_cancellation_is_an_event_not_a_final_protocol():
    result = _parse_223_protocol_xml(CANCELLATION, source_document_type="protocolCancellation")

    assert result["purchase_number"] == "32616510615"
    assert result["protocol_number"] == "32616510615-01"
    assert result["protocol_type"] == "cancellation"
    assert result["source_document_guid"] == "cancel-guid"
    assert result["cancellation_reason"] == "Техническая ошибка"
    assert result["final_price"] is None



@pytest.mark.asyncio
async def test_apply_223_final_protocol_saves_supplier_participant_and_attachment(db_session):
    tender = Tender(
        registry_number="32616511806",
        title="Поставка комплектующих",
        subject="Поставка комплектующих",
        law=TenderLaw.FZ_223,
    )
    db_session.add(tender)
    await db_session.flush()

    protocol = _parse_223_protocol_xml(FINAL_PROTOCOL, source_document_type="purchaseProtocol")
    await apply_protocol(db_session, protocol)
    await db_session.commit()

    saved_protocol = (
        await db_session.execute(
            select(TenderProtocol).where(TenderProtocol.tender_id == tender.id)
        )
    ).scalar_one()
    assert saved_protocol.protocol_type == "final"
    assert saved_protocol.source_document_guid == "header-guid-1"
    assert saved_protocol.source_type_code == "250385"
    assert saved_protocol.raw_data["registrationNumber"] == "32616511806-01"
    assert saved_protocol.attachments[0]["content_uid"] == "file-uid"

    supplier = (
        await db_session.execute(select(Organization).where(Organization.inn == "6450000000"))
    ).scalar_one()
    participant = (
        await db_session.execute(
            select(TenderParticipant).where(
                TenderParticipant.tender_id == tender.id,
                TenderParticipant.organization_id == supplier.id,
            )
        )
    ).scalar_one()
    assert participant.result == ParticipantResult.WON
    assert float(participant.bid_price) == 80
    assert tender.winner_organization_id == supplier.id
    assert tender.final_price == 80
    assert tender.participants_count is None
    assert tender.procedure_date.isoformat().endswith("+04:00")
    assert tender.procedure_date_has_time is True
    winner_change = (
        await db_session.execute(
            select(TenderChange).where(
                TenderChange.tender_id == tender.id,
                TenderChange.field_name == "winner_organization",
            )
        )
    ).scalar_one()
    assert winner_change.new_value == "ООО Поставщик"

    document = (
        await db_session.execute(
            select(TenderDocument).where(TenderDocument.tender_id == tender.id)
        )
    ).scalar_one()
    assert document.file_url == "https://zakupki.gov.ru/file.pdf"



def test_parse_real_public_eis_223_protocol_fixture():
    fixture = Path(__file__).parent / "fixtures" / "223_protocol_real.xml"
    result = _parse_223_protocol_xml(fixture.read_bytes(), source_document_type="purchaseProtocol")

    assert result["purchase_number"] == "32616511806"
    assert result["protocol_number"] == "32616511806-01"
    assert result["source_type_code"] == "250385"
    assert result["source_type_name"] == "Итоговый протокол"
    assert result["protocol_type"] == "final"
    assert result["participants_count"] is None
    assert result["applications"][0]["app_number"] == "1"
    assert result["applications"][0]["rating"] == 1
    assert result["applications"][0]["lot_subject"] == "Поставка комплектующих к компьютеру"
    assert result["applications"][0]["admitted"] is True
    assert result["final_price"] == 124000
    assert result["attachments"][0]["file_name"] == "Протокол.PDF"
    assert result["attachments"][0]["url"].startswith("https://zakupki.gov.ru/223/filestore/")



def test_parse_real_public_eis_223_paep_fixture():
    fixture = Path(__file__).parent / "fixtures" / "223_protocol_paep_real.xml"
    result = _parse_223_protocol_xml(fixture.read_bytes(), source_document_type="purchaseProtocolPAEP")

    assert result["purchase_number"] == "32616495567"
    assert result["protocol_number"] == "32616495567-01"
    assert result["protocol_type"] == "paep"
    assert result["applications"][0]["last_price"] == 562041
    assert "6 340" in result["applications"][0]["raw_data"]["commodityAmount"]
    assert result["lots"][0]["subject"] == "Поставка горюче-смазочных материалов"
    assert result["attachments"][0]["url"].startswith("https://zakupki.gov.ru/223/filestore/")


def test_parse_real_public_eis_223_cancellation_fixture():
    fixture = Path(__file__).parent / "fixtures" / "223_protocol_cancellation_real.xml"
    result = _parse_223_protocol_xml(fixture.read_bytes(), source_document_type="protocolCancellation")

    assert result["purchase_number"] == "32616510615"
    assert result["protocol_number"] == "32616510615-01"
    assert result["protocol_type"] == "cancellation"
    assert result["source_type_name"] == "Отмена: Итоговый протокол"
    assert result["cancellation_reason"] == "Техническая ошибка"
    assert result["cancellation_date"].endswith("+04:00")
    assert result["attachments"][0]["url"].startswith("https://zakupki.gov.ru/223/filestore/")



def test_parse_223_lot_allocation_document_without_assuming_purchase_protocol_schema():
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <ns2:protocolLotAllocation xmlns:ns2="http://zakupki.gov.ru/223fz/purchase/1">
      <header><guid>lot-allocation-guid</guid></header>
      <ns2:body><ns2:item><ns2:protocolLotAllocationData>
        <ns2:purchaseInfo><ns2:purchaseNoticeNumber>32616500001</ns2:purchaseNoticeNumber></ns2:purchaseInfo>
        <ns2:publicationDateTime>2026-10-27T10:00:00</ns2:publicationDateTime>
        <ns2:allocationInfo><ns2:lotGuid>lot-1</ns2:lotGuid><ns2:lotNumber>1</ns2:lotNumber></ns2:allocationInfo>
      </ns2:protocolLotAllocationData></ns2:item></ns2:body>
    </ns2:protocolLotAllocation>
    """.encode("utf-8")
    result = _parse_223_protocol_xml(xml, source_document_type="protocolLotAllocation")

    assert result["purchase_number"] == "32616500001"
    assert result["protocol_type"] == "lot_allocation"
    assert result["source_document_guid"] == "lot-allocation-guid"
    assert result["raw_data"]["allocationInfo"]["lotGuid"] == "lot-1"


def test_xml_to_json_preserves_leaf_attributes_and_repeated_elements():
    root = ET.fromstring(
        '<root><accepted code="decision">T</accepted>'
        '<items><item id="1"/><item id="2"/></items></root>'
    )

    assert _xml_to_json(root) == {
        "accepted": {"#text": "T", "@code": "decision"},
        "items": {"item": [{"@id": "1"}, {"@id": "2"}]},
    }


def test_protocol_participant_count_is_unknown_when_some_applications_are_anonymous():
    result = _parse_223_protocol_xml(FINAL_PROTOCOL, source_document_type="purchaseProtocol")

    # There are two application rows, but only one disclosed INN. Counting
    # rows as distinct suppliers would fabricate the number of participants.
    assert result["participants_count"] is None



@pytest.mark.asyncio
async def test_sync_223_lot_items_persists_and_updates_nested_items(db_session):
    tender = Tender(
        registry_number="32616599999",
        title="Закупка с несколькими позициями",
        subject="Закупка с несколькими позициями",
        law=TenderLaw.FZ_223,
    )
    db_session.add(tender)
    await db_session.flush()

    initial_items = [
        {"guid": "item-1", "ordinal_number": "1", "name": "Насос", "okpd2": "28.13.14.110", "raw_data": {"qty": "2"}},
        {"guid": "item-2", "ordinal_number": "2", "name": "Электродвигатель", "okpd2": "27.11.24.000", "raw_data": {"qty": "1"}},
    ]
    await _sync_lots(
        db_session,
        tender_id=tender.id,
        lots=[{
            "lot_number": "1",
            "subject": "Поставка оборудования",
            "items": initial_items,
        }],
    )
    await db_session.flush()

    saved = (
        await db_session.execute(
            select(TenderLot).where(TenderLot.tender_id == tender.id, TenderLot.lot_number == "1")
        )
    ).scalar_one()
    assert saved.items == initial_items
    assert len(saved.items) == 2

    updated_items = [*initial_items, {
        "guid": "item-3",
        "ordinal_number": "3",
        "name": "Частотный преобразователь",
        "okpd2": "27.11.50.120",
        "raw_data": {"qty": "1"},
    }]
    await _sync_lots(
        db_session,
        tender_id=tender.id,
        lots=[{
            "lot_number": "1",
            "subject": "Обновлённая поставка оборудования",
            "nmck": 123456.78,
            "okpd2": "28.13.14.110",
            "quantity": 3,
            "unit": "Штука",
            "items": updated_items,
        }],
    )
    await db_session.flush()
    await db_session.refresh(saved)
    assert len(saved.items) == 3
    assert saved.items[-1]["name"] == "Частотный преобразователь"
    assert saved.subject == "Обновлённая поставка оборудования"
    assert float(saved.nmck) == 123456.78
    assert saved.okpd2 == "28.13.14.110"
    assert float(saved.quantity) == 3
    assert saved.unit == "Штука"
    changed = (
        await db_session.execute(
            select(TenderChange).where(
                TenderChange.tender_id == tender.id,
                TenderChange.field_name == "lot_subject_updated",
            )
        )
    ).scalar_one()
    assert changed.new_value == "Обновлённая поставка оборудования"
