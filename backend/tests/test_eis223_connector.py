"""
Тесты коннектора 223-ФЗ (app/connectors/eis223.py) — разбор реального
образца извещения, полученного вживую 2026-12-01 через getDocsIP/
getDocsByOrgRegion (subsystemType=RI223, documentType223=purchaseNotice) тем
же токеном, что уже рабочий для 44-ФЗ. Образец взят из реального ответа ЕИС
(реестровый номер 32616634969, Саратовская область), с вырезанным
содержимым <signature> (огромный base64, не нужен для теста) — остальная
структура не тронута.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.connectors.base import ConnectorUnavailableError
from app.connectors.eis223 import Eis223Connector, _guess_procedure_type, _parse_223_notification_xml, _parse_223_protocol_xml
from app.models.enums import ProcedureType, TenderLaw, TenderStatus

_SAMPLE_NOTICE_223_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<ns2:purchaseNotice xsi:schemaLocation="https://zakupki.gov.ru/223/integration/schema/TFF-16.2 https://zakupki.gov.ru/223/integration/schema/TFF-16.2/purchase.xsd" xmlns="http://zakupki.gov.ru/223fz/types/1" xmlns:ns2="http://zakupki.gov.ru/223fz/purchase/1" xmlns:ns4="http://zakupki.gov.ru/223fz/agencyRelation/1" xmlns:ns3="http://zakupki.gov.ru/223fz/dishonestSupplier/1" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:ns6="http://zakupki.gov.ru/223fz/contract/1" xmlns:ns5="http://zakupki.gov.ru/223fz/complaint/1" xmlns:ns30="http://zakupki.gov.ru/223fz/ecp-packet/1" xmlns:ns8="http://zakupki.gov.ru/223fz/customerRegistry/1" xmlns:ns7="http://zakupki.gov.ru/223fz/customerAccredited/1" xmlns:ns13="http://zakupki.gov.ru/223fz/machineryListInfo/1" xmlns:ns9="http://zakupki.gov.ru/223fz/decisionSuspension/1" xmlns:ns12="http://zakupki.gov.ru/223fz/exclusion/1" xmlns:ns11="http://zakupki.gov.ru/223fz/disagreementProtocol/1" xmlns:ns10="http://zakupki.gov.ru/223fz/detachedRights/1" xmlns:ns17="http://zakupki.gov.ru/223fz/purchasePlan/1" xmlns:ns16="http://zakupki.gov.ru/223fz/orderClauseList/1" xmlns:ns15="http://zakupki.gov.ru/223fz/notificationIssue/1" xmlns:ns14="http://zakupki.gov.ru/223fz/missedNotice/1" xmlns:ns19="http://zakupki.gov.ru/223fz/purchasePlanAdditionalPosition/1" xmlns:ns18="http://zakupki.gov.ru/223fz/purchasePlanUpdatePositionDataType/1" xmlns:ns20="http://zakupki.gov.ru/223fz/purchasePlanProject/1" xmlns:ns24="http://zakupki.gov.ru/223fz/stopCommodity/1" xmlns:ns23="http://zakupki.gov.ru/223fz/revenue/1" xmlns:ns22="http://zakupki.gov.ru/223fz/reference/1" xmlns:ns21="http://zakupki.gov.ru/223fz/purchasePlanProjectAdditionalPosition/1" xmlns:ns28="http://zakupki.gov.ru/223fz/integration/1" xmlns:ns27="http://zakupki.gov.ru/223fz/guarantee/1" xmlns:ns26="http://zakupki.gov.ru/223fz/webRequest/1" xmlns:ns25="http://zakupki.gov.ru/223fz/typalOrderClauseList/1" xmlns:ns29="http://zakupki.gov.ru/223fz/ecp-packetSpec/1">
    <header>
        <guid>d1488211-2501-4f54-97b4-42fac7056267</guid>
        <createDateTime>2026-11-30T07:21:30</createDateTime>
    </header>
    <ns2:extendedType>
        <contentUid>01A22AAF840E72A5A577187203390E9A</contentUid>
        <cryptoSigns>
            <signature></signature>
        </cryptoSigns>
        <xsltFileDsUid>80E08677626442D3A4C13E42F5969A16</xsltFileDsUid>
    </ns2:extendedType>
    <ns2:body>
        <ns2:item>
            <guid>fe0df722-006e-46a0-9f66-3cc3f6032558</guid>
            <ns2:purchaseNoticeData>
                <ns2:guid>fe0df722-006e-46a0-9f66-3cc3f6032558</ns2:guid>
                <ns2:createDateTime>2026-11-30T07:19:11</ns2:createDateTime>
                <ns2:urlEIS>https://lk.zakupki.gov.ru/223/purchase/private/purchase/notice-info/details.html?noticeInfoId=20569460</ns2:urlEIS>
                <ns2:urlVSRZ>https://223.rts-tender.ru/supplier/auction/Trade/View.aspx?Id=4125569</ns2:urlVSRZ>
                <ns2:registrationNumber>32616634969</ns2:registrationNumber>
                <ns2:name>Поставка источников бесперебойного питания</ns2:name>
                <ns2:customer>
                    <mainInfo>
                        <fullName>ГОСУДАРСТВЕННОЕ АВТОНОМНОЕ ПРОФЕССИОНАЛЬНОЕ ОБРАЗОВАТЕЛЬНОЕ УЧРЕЖДЕНИЕ САРАТОВСКОЙ ОБЛАСТИ "ЭНГЕЛЬССКИЙ ПРОМЫШЛЕННО-ЭКОНОМИЧЕСКИЙ КОЛЛЕДЖ"</fullName>
                        <shortName>ГАПОУ СО "ЭПЭК"</shortName>
                        <iko>56449008944644901001</iko>
                        <inn>6449008944</inn>
                        <kpp>644901001</kpp>
                        <ogrn>1026401986236</ogrn>
                        <legalAddress>413100, САРАТОВСКАЯ ОБЛАСТЬ, Г.. ЭНГЕЛЬС, УЛ. НЕСТЕРОВА, Д. 3, -</legalAddress>
                        <postalAddress>413100, обл. Саратовская, г. Энгельс, ул. Нестерова, д. 3, дом 3</postalAddress>
                        <email>promeco-engels@yandex.ru</email>
                        <okato>63450000000</okato>
                        <okopf>75201</okopf>
                        <okopfName>Государственные автономные учреждения субъектов Российской Федерации</okopfName>
                        <okpo>00208628</okpo>
                        <okfs>13</okfs>
                        <okfsName>Собственность субъектов Российской Федерации</okfsName>
                        <timeZone>
                            <offset>0</offset>
                            <name>МСК (СГВ+3) Москва, Волгоград</name>
                        </timeZone>
                        <region>САРАТОВСКАЯ ОБЛАСТЬ</region>
                        <autonomousAgencyType>SUBJECT</autonomousAgencyType>
                    </mainInfo>
                </ns2:customer>
                <ns2:purchaseMethodCode>633980</ns2:purchaseMethodCode>
                <ns2:purchaseCodeName>Закупка у единственного поставщика (подрядчика, исполнителя) в электронной форме среди субъектов МСП</ns2:purchaseCodeName>
                <ns2:placer>
                    <mainInfo>
                        <fullName>ГОСУДАРСТВЕННОЕ АВТОНОМНОЕ ПРОФЕССИОНАЛЬНОЕ ОБРАЗОВАТЕЛЬНОЕ УЧРЕЖДЕНИЕ САРАТОВСКОЙ ОБЛАСТИ "ЭНГЕЛЬССКИЙ ПРОМЫШЛЕННО-ЭКОНОМИЧЕСКИЙ КОЛЛЕДЖ"</fullName>
                        <shortName>ГАПОУ СО "ЭПЭК"</shortName>
                        <iko>56449008944644901001</iko>
                        <inn>6449008944</inn>
                        <kpp>644901001</kpp>
                        <ogrn>1026401986236</ogrn>
                        <legalAddress>413100, САРАТОВСКАЯ ОБЛАСТЬ, Г.. ЭНГЕЛЬС, УЛ. НЕСТЕРОВА, Д. 3, -</legalAddress>
                        <postalAddress>413100, обл. Саратовская, г. Энгельс, ул. Нестерова, д. 3, дом 3</postalAddress>
                        <email>promeco-engels@yandex.ru</email>
                        <okato>63450000000</okato>
                        <okopf>75201</okopf>
                        <okopfName>Государственные автономные учреждения субъектов Российской Федерации</okopfName>
                        <okpo>00208628</okpo>
                        <okfs>13</okfs>
                        <okfsName>Собственность субъектов Российской Федерации</okfsName>
                        <timeZone>
                            <offset>0</offset>
                            <name>МСК (СГВ+3) Москва, Волгоград</name>
                        </timeZone>
                        <region>САРАТОВСКАЯ ОБЛАСТЬ</region>
                        <autonomousAgencyType>SUBJECT</autonomousAgencyType>
                    </mainInfo>
                </ns2:placer>
                <ns2:contact>
                    <firstName>М.</firstName>
                    <middleName>А.</middleName>
                    <lastName>КУКУШКИН</lastName>
                    <phone>+7 (8453) 568366</phone>
                    <email>promeco-engels@yandex.ru</email>
                </ns2:contact>
                <ns2:publicationDateTime>2026-11-30T07:21:27</ns2:publicationDateTime>
                <ns2:documentationDelivery>
                    <deliveryStartDateTime>2026-11-27</deliveryStartDateTime>
                    <deliveryEndDateTime>2026-12-02</deliveryEndDateTime>
                    <place>Электронная площадка РТС-тендер (http://www.rts-tender.ru) и Официальный сайт (http://zakupki.gov.ru)</place>
                    <procedure>В электронной форме на площадке РТС-тендер (http://www.rts-tender.ru) и Официальном сайте (http://zakupki.gov.ru)</procedure>
                </ns2:documentationDelivery>
                <ns2:status>P</ns2:status>
                <ns2:version>2</ns2:version>
                <ns2:modificationDescription>Приведение технических характеристик в документации в соответствие с описанием объекта закупки</ns2:modificationDescription>
                <ns2:notDishonest>true</ns2:notDishonest>
                <ns2:attachments>
                    <totalDocumentsCount>4</totalDocumentsCount>
                    <document>
                        <guid>76932e91-5fa6-46b0-a9d9-63457da90f02</guid>
                        <createDateTime>2026-11-27T12:16:44</createDateTime>
                        <fileName>НМЦД.xlsx</fileName>
                        <description>НМЦД.xlsx</description>
                        <url>https://zakupki.gov.ru/223/filestore/public/1.0/download/fz223/file.html?uid=FED1F35AEDBB47D9AE8DF7ECEA9E151B</url>
                        <contentUid>FED1F35AEDBB47D9AE8DF7ECEA9E151B</contentUid>
                        <cryptoSigns>
                            <signature></signature>
                        </cryptoSigns>
                    </document>
                    <document>
                        <guid>1da9e802-b566-4a64-8f29-0048a109544c</guid>
                        <createDateTime>2026-11-27T12:16:44</createDateTime>
                        <fileName>Описание закупки.docx</fileName>
                        <description>Описание закупки.docx</description>
                        <url>https://zakupki.gov.ru/223/filestore/public/1.0/download/fz223/file.html?uid=99EB3466D41D4B9DB9621AD0389E1466</url>
                        <contentUid>99EB3466D41D4B9DB9621AD0389E1466</contentUid>
                        <cryptoSigns>
                            <signature></signature>
                        </cryptoSigns>
                    </document>
                    <document>
                        <guid>4c839664-3b8b-4c96-8c34-314960955394</guid>
                        <createDateTime>2026-11-30T07:13:53</createDateTime>
                        <fileName>Документация.docx</fileName>
                        <description>Документация.docx</description>
                        <url>https://zakupki.gov.ru/223/filestore/public/1.0/download/fz223/file.html?uid=B18EFD2A1EC3408884317DEBF42ED4B1</url>
                        <contentUid>B18EFD2A1EC3408884317DEBF42ED4B1</contentUid>
                        <cryptoSigns>
                            <signature></signature>
                        </cryptoSigns>
                    </document>
                    <document>
                        <guid>18cad07b-49ac-4780-83bd-5b9a52953e88</guid>
                        <createDateTime>2026-11-27T12:16:44</createDateTime>
                        <fileName>Проект договора.docx</fileName>
                        <description>Проект договора.docx</description>
                        <url>https://zakupki.gov.ru/223/filestore/public/1.0/download/fz223/file.html?uid=0D8AC34CEE8F43BBA681832A18A398C9</url>
                        <contentUid>0D8AC34CEE8F43BBA681832A18A398C9</contentUid>
                        <cryptoSigns>
                            <signature></signature>
                        </cryptoSigns>
                    </document>
                </ns2:attachments>
                <ns2:modificationDate>2026-11-30T07:21:15</ns2:modificationDate>
                <ns2:saveUserId>88477</ns2:saveUserId>
                <ns2:deliveryPlaceIndication>DIFFERENT_PLACE</ns2:deliveryPlaceIndication>
                <ns2:emergency>false</ns2:emergency>
                <ns2:jointPurchase>false</ns2:jointPurchase>
                <ns2:hidePurchase>false</ns2:hidePurchase>
                <ns2:changeDecisionDate>2026-11-30</ns2:changeDecisionDate>
                <ns2:antimonopolyDecisionTaken>false</ns2:antimonopolyDecisionTaken>
                <ns2:applSubmisionPlace>Электронная площадка РТС-тендер (http://www.rts-tender.ru)</ns2:applSubmisionPlace>
                <ns2:applSubmisionStartDate>2026-11-27</ns2:applSubmisionStartDate>
                <ns2:applSubmisionOrder>В соответствии с документацией о закупке</ns2:applSubmisionOrder>
                <ns2:summingupOrder>В соответствии с документацией о закупке</ns2:summingupOrder>
                <ns2:electronicPlaceInfo>
                    <name>РТС-тендер</name>
                    <url>www.rts-tender.ru</url>
                    <electronicPlaceId>1698</electronicPlaceId>
                </ns2:electronicPlaceInfo>
                <ns2:placingProcedure>
                    <ns2:summingupDateTime>2026-12-02T23:59:59</ns2:summingupDateTime>
                    <ns2:summingupPlace>413100, Российская Федерация, Саратовская обл., г. Энгельс, ул. Нестерова, 3, ОКАТО: 63250501000</ns2:summingupPlace>
                </ns2:placingProcedure>
                <ns2:submissionCloseDateTime>2026-12-02T08:00:00</ns2:submissionCloseDateTime>
                <ns2:isLotOriented>false</ns2:isLotOriented>
                <ns2:lots>
                    <lot>
                        <guid>556278ef-9c71-4ddb-9898-565be1c580cd</guid>
                        <ordinalNumber>1</ordinalNumber>
                        <lotEditEnabled>true</lotEditEnabled>
                        <lotData>
                            <subject>Поставка источников бесперебойного питания</subject>
                            <currency>
                                <code>RUB</code>
                                <digitalCode>643</digitalCode>
                                <name>Российский рубль</name>
                            </currency>
                            <initialSum>78801.25</initialSum>
                            <deliveryPlace>
                                <state>Приволжский федеральный округ</state>
                                <region>Саратовская   обл</region>
                                <regionOkato>63000000000</regionOkato>
                                <address>413100 Саратовская область, г. Энгельс, ул. Нестерова, д.3</address>
                            </deliveryPlace>
                            <lotItems>
                                <newCodes>true</newCodes>
                                <superiorityNationalRegime>false</superiorityNationalRegime>
                                <lotItem>
                                    <guid>51d72983-41c2-4713-89f2-1acc977b5295</guid>
                                    <ordinalNumber>1</ordinalNumber>
                                    <okpd2>
                                        <code>26.20.40.111</code>
                                        <name>Источники бесперебойного питания</name>
                                    </okpd2>
                                    <okved2>
                                        <code>27.90.9</code>
                                        <name>Производство электрического оборудования прочего, не включенного в другие группировки</name>
                                    </okved2>
                                    <okei>
                                        <code>796</code>
                                        <name>Штука</name>
                                    </okei>
                                    <qty>5.00000</qty>
                                    <prohibitionNationalRegime>false</prohibitionNationalRegime>
                                    <constraintNationalRegime>true</constraintNationalRegime>
                                    <exceptionNationalRegime>false</exceptionNationalRegime>
                                </lotItem>
                            </lotItems>
                            <forSmallOrMiddle>true</forSmallOrMiddle>
                            <excludePurchaseFromPlan>false</excludePurchaseFromPlan>
                            <subcontractorsRequirement>false</subcontractorsRequirement>
                            <ignoredPurchase>false</ignoredPurchase>
                            <centralized>false</centralized>
                        </lotData>
                        <deliveryPlaceIndication>GL</deliveryPlaceIndication>
                        <jointLotData>
                            <jointLot>false</jointLot>
                        </jointLotData>
                        <lotPlanInfo>
                            <planRegistrationNumber>2250847623</planRegistrationNumber>
                            <planGuid>b160119d-57e8-47e2-a1ee-023ec07c658b</planGuid>
                            <positionNumber>34</positionNumber>
                            <lotPlanPosition>COMMODITY</lotPlanPosition>
                            <positionGuid>060b170b-e080-4272-9599-0f656f05f2ed</positionGuid>
                        </lotPlanInfo>
                        <cancelled>false</cancelled>
                    </lot>
                </ns2:lots>
            </ns2:purchaseNoticeData>
        </ns2:item>
    </ns2:body>
</ns2:purchaseNotice>
"""


def test_parse_223_notification_xml_extracts_core_fields():
    card = _parse_223_notification_xml(_SAMPLE_NOTICE_223_XML.encode("utf-8"))

    assert card.registry_number == "32616634969"
    assert card.external_id == "32616634969"
    assert card.data["subject"] == "Поставка источников бесперебойного питания"
    assert card.data["nmck"] == 78801.25
    assert card.data["currency"] == "RUB"
    assert card.data["region"] == "САРАТОВСКАЯ ОБЛАСТЬ"
    assert card.data["status"] == TenderStatus.PUBLISHED
    assert card.data["procedure_type"] == ProcedureType.SINGLE_SUPPLIER


def test_223_final_protocol_contains_actual_procedure_date():
    fixture = Path(__file__).parent / "fixtures" / "223_protocol_real.xml"
    protocol = _parse_223_protocol_xml(fixture.read_bytes())
    assert protocol["protocol_type"] == "final"
    assert protocol["procedure_date"] == "2026-10-27T12:45:00+04:00"
    assert protocol["raw_data"]["__source_xml__"].startswith('<?xml version="1.0"')


def test_223_notice_reads_procedure_date_only_when_source_provides_it():
    xml = _SAMPLE_NOTICE_223_XML.replace(
        "<ns2:submissionCloseDateTime>",
        "<ns2:procedureDate>2026-12-03T10:30:00</ns2:procedureDate>\n                <ns2:submissionCloseDateTime>",
        1,
    )
    card = _parse_223_notification_xml(xml.encode("utf-8"))
    assert card.data["procedure_date_raw"] == "2026-12-03T10:30:00"

    without_date = _parse_223_notification_xml(_SAMPLE_NOTICE_223_XML.encode("utf-8"))
    assert without_date.data["procedure_date_raw"] is None


def test_parse_223_notification_xml_keeps_raw_dates_json_serializable():
    """
    card.data целиком уходит в TenderOrigin.raw_payload (JSON-колонка) —
    реальная ошибка, найденная при живой проверке через
    dedup.upsert_tender_from_card (date/datetime не JSON-сериализуемы).
    Поэтому в card.data должны быть сырые ISO-строки (*_raw), а не объекты
    date/datetime — разбор происходит только в extract_tender_defaults.
    """
    import json

    card = _parse_223_notification_xml(_SAMPLE_NOTICE_223_XML.encode("utf-8"))

    assert card.data["submission_end_date_raw"] == "2026-12-02T08:00:00"
    assert card.data["__source_xml__"].startswith('<?xml version="1.0"')
    assert "32616634969" in card.data["__source_xml__"]
    assert card.data["results_date_raw"] == "2026-12-02T23:59:59"
    assert card.data["publish_date_raw"] == "2026-11-30T07:21:27"
    assert isinstance(card.data["status"], str)
    assert isinstance(card.data["procedure_type"], str)

    # Весь data_dict обязан сериализоваться в JSON без ошибок.
    json.dumps(card.data)


def test_extract_tender_defaults_parses_real_dates_with_time():
    """
    В отличие от 44-ФЗ (где submission_end_date/procedure_date почти всегда
    приходят датой без времени — отсюда has_time-флаги), 223-ФЗ в этом
    образце честно отдаёт готовый datetime с реальным временем — проверяем,
    что секунды/часы не обнулены и has_time не занижен, уже на выходе
    extract_tender_defaults (реальные типизированные колонки Tender).
    """
    card = _parse_223_notification_xml(_SAMPLE_NOTICE_223_XML.encode("utf-8"))
    defaults = Eis223Connector().extract_tender_defaults(card)

    submission_end = defaults["submission_end_date"]
    assert submission_end.isoformat() == "2026-12-02T08:00:00"

    assert defaults["procedure_date"] is None
    results_date = defaults["results_date"]
    assert results_date.isoformat() == "2026-12-02T23:59:59"
    assert defaults["results_date_has_time"] is True

    assert defaults["publish_date"].isoformat() == "2026-11-30"


def test_parse_223_notification_xml_extracts_customer_and_contact():
    card = _parse_223_notification_xml(_SAMPLE_NOTICE_223_XML.encode("utf-8"))

    assert card.customer == {
        "inn": "6449008944",
        "kpp": "644901001",
        "name": 'ГАПОУ СО "ЭПЭК"',
        "full_name": (
            'ГОСУДАРСТВЕННОЕ АВТОНОМНОЕ ПРОФЕССИОНАЛЬНОЕ ОБРАЗОВАТЕЛЬНОЕ УЧРЕЖДЕНИЕ '
            'САРАТОВСКОЙ ОБЛАСТИ "ЭНГЕЛЬССКИЙ ПРОМЫШЛЕННО-ЭКОНОМИЧЕСКИЙ КОЛЛЕДЖ"'
        ),
        "region": "САРАТОВСКАЯ ОБЛАСТЬ",
    }

    # ns2:contact — прямой потомок purchaseNoticeData, НЕ вложен в
    # placer/customer (реальная структура, найденный баг при первой версии
    # парсера — contact искался не там и всегда был None).
    assert card.data["contact_person"] == "КУКУШКИН М. А."
    assert card.data["contact_phone"] == "+7 (8453) 568366"
    assert card.data["contact_email"] == "promeco-engels@yandex.ru"


def test_extract_tender_defaults_parses_submission_start_date():
    """
    applSubmisionStartDate — прямой потомок purchaseNoticeData (НЕ вложен
    никуда), дата без времени, добавлено 2026-12-02 из уже имевшегося
    реального образца (поле было, просто не читалось в первой версии).
    """
    card = _parse_223_notification_xml(_SAMPLE_NOTICE_223_XML.encode("utf-8"))
    defaults = Eis223Connector().extract_tender_defaults(card)

    assert defaults["submission_start_date"].isoformat() == "2026-11-27T00:00:00"


def test_parse_223_notification_xml_extracts_platform_and_href():
    card = _parse_223_notification_xml(_SAMPLE_NOTICE_223_XML.encode("utf-8"))

    assert card.data["platform_name"] == "РТС-тендер"
    assert card.data["platform_url"] == "www.rts-tender.ru"
    # Для перехода пользователя используем прямую карточку на ЭТП (urlVSRZ),
    # а приватная ссылка ЕИС остаётся отдельно в raw_payload.
    assert card.data["href"] == (
        "https://223.rts-tender.ru/supplier/auction/Trade/View.aspx?Id=4125569"
    )
    assert card.data["href_etp"] == card.data["href"]
    assert card.data["href_eis"] == (
        "https://lk.zakupki.gov.ru/223/purchase/private/purchase/notice-info/"
        "details.html?noticeInfoId=20569460"
    )


def test_parse_223_notification_xml_extracts_documents():
    card = _parse_223_notification_xml(_SAMPLE_NOTICE_223_XML.encode("utf-8"))

    assert len(card.documents) == 4
    file_names = {d["file_name"] for d in card.documents}
    assert file_names == {"НМЦД.xlsx", "Описание закупки.docx", "Документация.docx", "Проект договора.docx"}
    for doc in card.documents:
        assert doc["url"].startswith("https://zakupki.gov.ru/223/filestore/public/")


def test_parse_223_lot_preserves_every_nested_lot_item():
    second_item = """
                                    <lotItem>
                                        <guid>second-item-guid</guid>
                                        <ordinalNumber>2</ordinalNumber>
                                        <okpd2><code>26.20.40.112</code><name>Аккумуляторные батареи</name></okpd2>
                                        <okved2><code>27.20</code><name>Производство батарей</name></okved2>
                                        <okei><code>796</code><name>Штука</name></okei>
                                        <qty>3.00000</qty>
                                        <constraintNationalRegime>false</constraintNationalRegime>
                                    </lotItem>
    """
    xml = _SAMPLE_NOTICE_223_XML.replace(
        "                            </lotItems>",
        second_item + "                            </lotItems>",
        1,
    )
    card = _parse_223_notification_xml(xml.encode("utf-8"))

    assert len(card.lots) == 1
    items = card.lots[0]["items"]
    assert len(items) == 2
    assert items[0]["okpd2"] == "26.20.40.111"
    assert items[0]["name"] == "Источники бесперебойного питания"
    assert items[1]["guid"] == "second-item-guid"
    assert items[1]["okpd2"] == "26.20.40.112"
    assert items[1]["okved2"] == "27.20"
    assert items[1]["quantity"] == 3.0
    assert items[1]["raw_data"]["qty"] == "3.00000"


def test_parse_223_notification_xml_extracts_lots():
    card = _parse_223_notification_xml(_SAMPLE_NOTICE_223_XML.encode("utf-8"))

    assert len(card.lots) == 1
    lot = card.lots[0]
    assert lot["lot_number"] == "1"
    assert lot["subject"] == "Поставка источников бесперебойного питания"
    assert lot["nmck"] == 78801.25
    assert lot["okpd2"] == "26.20.40.111"
    assert lot["quantity"] == 5.0
    assert lot["unit"] == "Штука"
    assert card.data["sme_only"] is True
    assert card.data["delivery_region"] == "Саратовская обл"
    assert card.data["national_regime"] == ["restriction"]


def test_guess_procedure_type_from_real_purchase_code_names():
    """
    Сопоставление по тексту purchaseCodeName (реальные официальные
    формулировки способов закупки 223-ФЗ, не выдуманные) — таблицы числовых
    кодов нет, текст официальный и однозначный.
    """
    assert _guess_procedure_type(
        "Закупка у единственного поставщика (подрядчика, исполнителя) в электронной форме среди субъектов МСП"
    ) == ProcedureType.SINGLE_SUPPLIER
    assert _guess_procedure_type("Аукцион в электронной форме, участниками которого могут быть только СМП") == (
        ProcedureType.ELECTRONIC_AUCTION
    )
    assert _guess_procedure_type("Конкурс в электронной форме") == ProcedureType.OPEN_TENDER
    assert _guess_procedure_type("Запрос котировок в электронной форме") == ProcedureType.REQUEST_FOR_QUOTATIONS
    assert _guess_procedure_type("Запрос предложений в электронной форме") == ProcedureType.REQUEST_FOR_PROPOSALS
    assert _guess_procedure_type("Неизвестный способ закупки") == ProcedureType.OTHER
    assert _guess_procedure_type(None) == ProcedureType.OTHER


def test_parse_223_notification_xml_unknown_status_code_falls_back_honestly(caplog):
    """
    Статус 'P' подтверждён реальным образцом -> PUBLISHED. Любой другой код
    сохраняется как UNKNOWN с явным предупреждением в лог: таблица кодов
    статусов 223-ФЗ неизвестна целиком, поэтому неизвестный код нельзя
    автоматически считать опубликованным.
    """
    modified = _SAMPLE_NOTICE_223_XML.replace("<ns2:status>P</ns2:status>", "<ns2:status>X</ns2:status>")
    with caplog.at_level("WARNING"):
        card = _parse_223_notification_xml(modified.encode("utf-8"))

    assert card.data["status"] == TenderStatus.UNKNOWN
    assert any("неизвестный код статуса" in rec.message for rec in caplog.records)


def test_extract_tender_defaults_maps_to_real_tender_columns():
    """
    extract_tender_defaults должен отдать словарь буквальных имён колонок
    модели Tender (как ждёт dedup.upsert_tender_from_card) — в т.ч. law
    (FZ_223, не FZ_44) и source_url, собранный из ns2:urlVSRZ — прямой ссылки на ЭТП.
    """
    card = _parse_223_notification_xml(_SAMPLE_NOTICE_223_XML.encode("utf-8"))
    connector = Eis223Connector()

    defaults = connector.extract_tender_defaults(card)

    assert defaults["law"] == TenderLaw.FZ_223
    assert defaults["title"] == "Поставка источников бесперебойного питания"
    assert defaults["subject"] == "Поставка источников бесперебойного питания"
    assert defaults["nmck"] == 78801.25
    assert defaults["currency"] == "RUB"
    assert defaults["status"] == TenderStatus.PUBLISHED
    assert defaults["procedure_type"] == ProcedureType.SINGLE_SUPPLIER
    assert defaults["region"] == "САРАТОВСКАЯ ОБЛАСТЬ"
    assert defaults["okpd2"] == "26.20.40.111"
    assert defaults["sme_only"] is True
    assert defaults["participant_requirements"] == "Только субъекты МСП"
    assert defaults["national_regime"] == ["restriction"]
    assert defaults["delivery_region"] == "Саратовская обл"
    assert defaults["contact_person"] == "КУКУШКИН М. А."
    assert defaults["contact_phone"] == "+7 (8453) 568366"
    assert defaults["contact_email"] == "promeco-engels@yandex.ru"
    assert defaults["participant_requirements"] == "Только субъекты МСП"
    assert defaults["platform_name"] == "РТС-тендер"
    assert defaults["platform_url"] == "www.rts-tender.ru"
    assert defaults["source_url"] == (
        "https://223.rts-tender.ru/supplier/auction/Trade/View.aspx?Id=4125569"
    )
    # "href" — внутреннее имя поля в card.data, у самой модели Tender такой
    # колонки нет — defaults не должны его протащить как есть.
    assert "href" not in defaults



def test_223_notice_preserves_full_source_xml_and_method_metadata():
    card = _parse_223_notification_xml(_SAMPLE_NOTICE_223_XML.encode("utf-8"))

    assert card.data["registration_number"] == "32616634969"
    assert card.data["purchase_method_code"] == "633980"
    assert card.data["purchase_code_name"].startswith("Закупка у единственного поставщика")
    assert card.data["version"] == "2"
    assert card.data["modification_description"].startswith("Приведение технических характеристик")
    assert card.data["documentation_delivery"]["deliveryStartDateTime"] == "2026-11-27"
    assert card.data["source_xml"]["registrationNumber"] == "32616634969"
    assert "cryptoSigns" not in str(card.data["source_xml"])
    assert card.data["national_regime_known"] is True
    assert card.data["cancelled"] is False
    assert card.data["subcontractors_requirement"] is False
    assert card.data["emergency"] is False
    assert card.data["joint_purchase"] is False


def test_223_submission_start_date_preserves_date_only_flag():
    from app.connectors.eis import _parse_date_with_time_flag

    parsed, has_time = _parse_date_with_time_flag("2026-12-03")
    assert parsed is not None
    assert has_time is False



def test_unknown_223_status_is_not_misclassified_as_published():
    xml = _SAMPLE_NOTICE_223_XML.replace(
        "<ns2:status>P</ns2:status>",
        "<ns2:status>X</ns2:status>",
    )
    card = _parse_223_notification_xml(xml.encode("utf-8"))
    defaults = Eis223Connector().extract_tender_defaults(card)
    assert defaults["status"] == TenderStatus.UNKNOWN


@pytest.mark.asyncio
async def test_list_tenders_continues_when_one_223_notice_type_fails(monkeypatch, caplog):
    connector = Eis223Connector()
    monkeypatch.setattr(connector.settings, "eis_token", "test-token")
    monkeypatch.setattr(connector.settings, "eis_org_region", "64")
    monkeypatch.setattr(
        connector.settings,
        "eis_document_types_223",
        ["brokenNoticeType", "purchaseNotice", "purchaseNoticeAESMBO"],
    )

    queried_types = []
    downloaded_archives = []
    archive_url = "https://example.invalid/223-notices.zip"

    async def fake_fetch_archive_urls(*, exact_date, document_types=None, region=None):
        document_type = document_types[0]
        queried_types.append(document_type)
        if document_type == "brokenNoticeType":
            raise ConnectorUnavailableError("temporary EIS error")
        return [archive_url]

    async def fake_download_and_parse_archive(url):
        downloaded_archives.append(url)
        return []

    monkeypatch.setattr(connector, "_fetch_archive_urls", fake_fetch_archive_urls)
    monkeypatch.setattr(connector, "_download_and_parse_archive", fake_download_and_parse_archive)

    with caplog.at_level("WARNING"):
        refs = await connector.list_tenders()

    assert queried_types == ["brokenNoticeType", "purchaseNotice", "purchaseNoticeAESMBO"]
    # Один и тот же архив, возвращённый двумя типами, скачивается только один раз.
    assert downloaded_archives == [archive_url]
    assert refs == []
    assert len(connector.last_sync_errors) == 1
    assert any("частичная загрузка" in record.message for record in caplog.records)


def test_eis223_connector_accepts_multiple_configured_regions(monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("EIS_ORG_REGION", "64")
    monkeypatch.setenv("EIS_ORG_REGIONS", "64,77,78,64")
    get_settings.cache_clear()
    try:
        connector = Eis223Connector()
        assert connector._regions() == ["64", "77", "78"]
    finally:
        get_settings.cache_clear()


def test_223_cancelled_notice_overrides_published_status():
    xml = _SAMPLE_NOTICE_223_XML.replace(
        "<cancelled>false</cancelled>",
        "<cancelled>true</cancelled>",
    )
    card = _parse_223_notification_xml(xml.encode("utf-8"))
    assert card.data["cancelled"] is True
    assert card.data["status"] == "cancelled"


def test_223_subcontractor_sme_requirement_is_structured():
    xml = _SAMPLE_NOTICE_223_XML.replace(
        "<forSmallOrMiddle>true</forSmallOrMiddle>",
        "<forSmallOrMiddle>false</forSmallOrMiddle>",
    ).replace(
        "<subcontractorsRequirement>false</subcontractorsRequirement>",
        "<subcontractorsRequirement>true</subcontractorsRequirement>",
    )
    card = _parse_223_notification_xml(xml.encode("utf-8"))
    assert card.data["sme_participation_mode"] == "required_involvement"
    assert card.data["participant_requirements"] == "Требуется привлечение субъектов МСП к исполнению договора"


def test_eis223_connector_defaults_to_all_russian_regions(monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("EIS_ORG_REGION", "")
    monkeypatch.setenv("EIS_ORG_REGIONS", "")
    get_settings.cache_clear()
    try:
        assert Eis223Connector()._regions() == ["99"]
    finally:
        get_settings.cache_clear()
