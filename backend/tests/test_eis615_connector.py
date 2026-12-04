"""Проверки реальной структуры извещений ЕИС по ПП РФ № 615."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.connectors.eis615 import Eis615Connector, _parse_615_notification_xml
from app.models.enums import ProcedureType, TenderLaw


PP615_NOTIFICATION = """<?xml version="1.0" encoding="UTF-8"?>
<ns4:pprf615NotificationEF
 xmlns="http://zakupki.gov.ru/oos/pprf615types/1"
 xmlns:ns2="http://zakupki.gov.ru/oos/common/1"
 xmlns:ns4="http://zakupki.gov.ru/oos/printform/1"
 xmlns:ns3="http://zakupki.gov.ru/oos/base/1">
  <id>37343250</id>
  <versionNumber>1</versionNumber>
  <commonInfo>
    <purchaseNumber>203950000012401084</purchaseNumber>
    <docNumber>2039500000124010840001</docNumber>
    <purchaseObjectInfo>Капитальный ремонт крыши многоквартирного дома</purchaseObjectInfo>
    <docPublishDate>2024-10-17T10:35:21.869+07:00</docPublishDate>
    <href>https://zakupki.gov.ru/epz/order/notice/ea615/view/common-info.html?regNumber=203950000012401084</href>
  </commonInfo>
  <placingWayInfo>
    <code>EA615</code>
    <name>Электронный аукцион на выполнение работ по капитальному ремонту</name>
  </placingWayInfo>
  <attachmentsInfo>
    <attachmentInfo>
      <publishedContentId>3165BFFB70964FBA9A5334FFCADC9D9E</publishedContentId>
      <fileName>Проектная документация.docx</fileName>
      <fileSize>136.89 Кб</fileSize>
      <docDescription>Проектная документация</docDescription>
      <url>https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid=3165BFFB70964FBA9A5334FFCADC9D9E</url>
    </attachmentInfo>
  </attachmentsInfo>
  <purchaseResponsibleInfo>
    <responsibleOrgInfo>
      <fullName>ФОНД КАПИТАЛЬНОГО РЕМОНТА КУЗБАССА</fullName>
      <INN>4205997094</INN>
      <KPP>420501001</KPP>
      <region><fullName>Кемеровская область - Кузбасс</fullName></region>
    </responsibleOrgInfo>
    <responsibleInfo>
      <contactPerson>
        <lastName>Иванов</lastName><firstName>Иван</firstName><middleName>Иванович</middleName>
      </contactPerson>
      <contactEMail>contact@example.invalid</contactEMail>
      <contactPhone>+7-000-000-00-00</contactPhone>
    </responsibleInfo>
  </purchaseResponsibleInfo>
  <notificationInfo>
    <ETPInfo>
      <ns3:code>ETP_RTS</ns3:code><ns3:name>РТС-тендер</ns3:name><ns3:url>https://www.rts-tender.ru</ns3:url>
    </ETPInfo>
    <procedureInfo>
      <collectingEndDate>2024-10-25T17:00:00+07:00</collectingEndDate>
      <scoringDate>2024-10-28+07:00</scoringDate>
      <biddingDate>2024-10-31+07:00</biddingDate>
    </procedureInfo>
    <contractCondition>
      <maxPriceInfo>
        <maxPrice>242699.25</maxPrice>
        <applicationGuarantee><amount>2426.99</amount></applicationGuarantee>
        <contractGuarantee><amount>7280.98</amount></contractGuarantee>
      </maxPriceInfo>
      <kladrPlacesInfo>
        <kladrPlace>
          <kladr>
            <kladrCode>42000000000</kladrCode>
            <fullName>Российская Федерация, Кемеровская область - Кузбасс</fullName>
          </kladr>
          <deliveryPlace>г. Киселевск, ул. Большевистская, д. 6</deliveryPlace>
        </kladrPlace>
      </kladrPlacesInfo>
      <deliveryTerm>Не позднее 31.08.2025 года</deliveryTerm>
      <deliveryConditions>Оплата в соответствии с проектом договора</deliveryConditions>
    </contractCondition>
    <purchaseSubjectInfo>
      <ns3:code>7</ns3:code><ns3:name>Капитальный ремонт общего имущества многоквартирного дома</ns3:name>
    </purchaseSubjectInfo>
  </notificationInfo>
</ns4:pprf615NotificationEF>
""".encode("utf-8")


def test_parse_real_shape_pp615_notification_extracts_tender_customer_dates_and_documents():
    card = _parse_615_notification_xml(PP615_NOTIFICATION)

    assert card.registry_number == "203950000012401084"
    assert card.data["placing_way_code"] == "EA615"
    assert card.data["customer_inn"] == "4205997094"
    assert card.data["contact_person"] == "Иванов Иван Иванович"
    assert card.data["nmck_raw"] == "242699.25"
    assert card.data["delivery_address"] == "г. Киселевск, ул. Большевистская, д. 6"
    assert card.documents[0]["content_uid"] == "3165BFFB70964FBA9A5334FFCADC9D9E"
    assert card.lots[0]["nmck"] == 242699.25


def test_pp615_defaults_preserve_date_only_flags_and_security_amounts():
    connector = Eis615Connector()
    card = _parse_615_notification_xml(PP615_NOTIFICATION)

    defaults = connector.extract_tender_defaults(card)

    assert defaults["law"] == TenderLaw.PP_615
    assert defaults["procedure_type"] == ProcedureType.ELECTRONIC_AUCTION
    assert defaults["nmck"] == 242699.25
    assert defaults["submission_end_date"].isoformat().startswith("2024-10-25T17:00:00")
    assert defaults["submission_end_date_has_time"] is True
    assert defaults["procedure_date"].date().isoformat() == "2024-10-31"
    assert defaults["procedure_date_has_time"] is False
    assert defaults["results_date"].date().isoformat() == "2024-10-28"
    assert defaults["results_date_has_time"] is False
    assert defaults["bid_security_amount"] == 2426.99
    assert defaults["contract_security_amount"] == 7280.98
    assert defaults["bid_security_required"] is True
    assert defaults["contract_security_required"] is True


@pytest.mark.asyncio
async def test_pp615_connector_requests_the_official_pprf615_subsystem():
    connector = Eis615Connector()
    connector.settings = SimpleNamespace(
        eis_token="test-token",
        eis_org_region="42",
        eis_subsystem_type_615="PPRF615",
        eis_document_types_615=["pprf615NotificationEF"],
    )

    class FakeClient:
        envelope = None

        async def get_docs_ip(self, envelope):
            self.envelope = envelope
            return SimpleNamespace(
                status_code=200,
                body=b"""<Envelope><Body><getDocsByOrgRegionResponse>
                  <dataInfo><archiveUrl>https://example.invalid/615.zip</archiveUrl></dataInfo>
                </getDocsByOrgRegionResponse></Body></Envelope>""",
            )

    connector.client = FakeClient()
    urls = await connector._fetch_archive_urls("2026-12-03+03:00")

    assert urls == ["https://example.invalid/615.zip"]
    assert "<subsystemType>PPRF615</subsystemType>" in connector.client.envelope
    assert "<documentType44>pprf615NotificationEF</documentType44>" in connector.client.envelope
    assert "<orgRegion>42</orgRegion>" in connector.client.envelope
