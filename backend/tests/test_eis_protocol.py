"""
Разбор протокола подведения итогов (epProtocolEF2020Final) — структура
скопирована (упрощённо, с реальными тегами и их вложенностью) с настоящего
файла, выгруженного пользователем через dump_protocol.py 2026-11-25:
документ ПУБЛИЧНЫЙ (isDistributedPublicly=true, подтверждено официальным
справочником nsiDocumentTypes), участники в нём анонимны — только appNumber,
finalPrice, appRating и построчные решения комиссии, без названия/ИНН
организации. Это НЕ пробел в реализации, а особенность самого документа —
см. комментарий в _parse_protocol_xml.
"""

import asyncio
from datetime import datetime, timezone

from app.connectors.eis import _parse_protocol_xml
from app.database import async_session_maker
from app.models import Organization, OrganizationRole, Tender, TenderLaw, TenderProtocol
from app.services.dedup import apply_protocol

_SAMPLE_PROTOCOL_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<ns3:export xmlns:ns4="http://zakupki.gov.ru/oos/common/1" xmlns:ns5="http://zakupki.gov.ru/oos/EPtypes/1" xmlns:ns3="http://zakupki.gov.ru/oos/export/1">
    <ns3:epProtocolEF2020Final schemeVersion="16.3">
        <ns5:commonInfo>
            <ns5:purchaseNumber>0360200048126000999</ns5:purchaseNumber>
            <ns5:docNumber>ИЭА1</ns5:docNumber>
            <ns5:publishDTInEIS>2026-11-24T07:50:56+04:00</ns5:publishDTInEIS>
        </ns5:commonInfo>
        <ns5:protocolInfo>
            <ns5:commissionInfo>
                <ns4:commissionName>Комиссия</ns4:commissionName>
                <ns4:commissionMembers>
                    <ns4:commissionMember>
                        <ns4:memberNumber>194746</ns4:memberNumber>
                        <ns4:nameInfo>
                            <ns4:lastName>Гарева</ns4:lastName>
                            <ns4:firstName>Оксана</ns4:firstName>
                            <ns4:middleName>Геннадьевна</ns4:middleName>
                        </ns4:nameInfo>
                        <ns4:role>
                            <ns4:code>4</ns4:code>
                            <ns4:name>Член комиссии</ns4:name>
                            <ns4:rightVote>true</ns4:rightVote>
                        </ns4:role>
                    </ns4:commissionMember>
                </ns4:commissionMembers>
            </ns5:commissionInfo>
            <ns5:applicationsInfo>
                <ns5:applicationInfo>
                    <ns5:commonInfo>
                        <ns5:appNumber>3781372</ns5:appNumber>
                        <ns5:appDT>2026-11-13T15:14:23+04:00</ns5:appDT>
                        <ns5:admissionResultsInfo>
                            <ns5:admissionResultInfo>
                                <ns5:commissionMemberInfo>
                                    <ns4:memberNumber>194746</ns4:memberNumber>
                                    <ns4:nameInfo>
                                        <ns4:lastName>Гарева</ns4:lastName>
                                    </ns4:nameInfo>
                                </ns5:commissionMemberInfo>
                                <ns5:admitted>true</ns5:admitted>
                            </ns5:admissionResultInfo>
                        </ns5:admissionResultsInfo>
                    </ns5:commonInfo>
                    <ns5:finalPrice>86517.85</ns5:finalPrice>
                    <ns5:admittedInfo>
                        <ns5:appAdmittedInfo>
                            <ns5:admitted>true</ns5:admitted>
                            <ns5:appRating>1</ns5:appRating>
                        </ns5:appAdmittedInfo>
                    </ns5:admittedInfo>
                </ns5:applicationInfo>
                <ns5:applicationInfo>
                    <ns5:commonInfo>
                        <ns5:appNumber>3812678</ns5:appNumber>
                        <ns5:appDT>2026-11-14T09:00:00+04:00</ns5:appDT>
                    </ns5:commonInfo>
                    <ns5:finalPrice>95600.04</ns5:finalPrice>
                    <ns5:admittedInfo>
                        <ns5:appAdmittedInfo>
                            <ns5:admitted>true</ns5:admitted>
                            <ns5:appRating>2</ns5:appRating>
                        </ns5:appAdmittedInfo>
                    </ns5:admittedInfo>
                </ns5:applicationInfo>
            </ns5:applicationsInfo>
        </ns5:protocolInfo>
    </ns3:epProtocolEF2020Final>
</ns3:export>
"""


def test_parse_protocol_xml_extracts_commission_and_applications():
    protocol = _parse_protocol_xml(_SAMPLE_PROTOCOL_XML.encode("utf-8"))

    assert protocol["purchase_number"] == "0360200048126000999"
    assert protocol["protocol_number"] == "ИЭА1"
    assert protocol["final_price"] == 86517.85  # заявка с rating=1 (минимальная цена)
    assert protocol["participants_count"] == 2
    assert protocol["protocol_type"] == "final"
    assert protocol["is_final"] is True
    assert protocol["source_document_type"] == "epProtocolEF2020Final"
    assert protocol["protocol_date"] == "2026-11-24T07:50:56+04:00"
    assert protocol["raw_data"]["__source_xml__"].startswith('<?xml version="1.0"')
    assert "0360200048126000999" in protocol["raw_data"]["__source_xml__"]

    assert len(protocol["commission_members"]) == 1
    assert protocol["commission_members"][0]["last_name"] == "Гарева"
    assert protocol["commission_members"][0]["role_name"] == "Член комиссии"

    assert len(protocol["applications"]) == 2
    first = protocol["applications"][0]
    assert first["app_number"] == "3781372"
    assert first["final_price"] == 86517.85
    assert first["rating"] == 1
    assert first["admitted"] is True
    assert first["admission_by_member"][0]["last_name"] == "Гарева"
    assert first["admission_by_member"][0]["admitted"] == "true"


def test_parse_intermediate_44_protocol_preserves_xml_without_marking_final():
    xml = """<?xml version="1.0"?>
    <export xmlns="http://zakupki.gov.ru/oos/export/1">
      <epProtocolEOK1>
        <commonInfo>
          <purchaseNumber>0360200048126000999</purchaseNumber>
          <docNumber>ОК1</docNumber>
          <procedureDT>2026-11-20T10:00:00+03:00</procedureDT>
          <publishDTInEIS>2026-11-21T12:30:00+03:00</publishDTInEIS>
        </commonInfo>
        <protocolInfo>
          <applicationsInfo>
            <applicationInfo><finalPrice>100000</finalPrice></applicationInfo>
            <applicationInfo><finalPrice>90000</finalPrice></applicationInfo>
          </applicationsInfo>
        </protocolInfo>
      </epProtocolEOK1>
    </export>"""
    protocol = _parse_protocol_xml(
        xml.encode("utf-8"), source_document_type="epProtocolEOK1"
    )

    assert protocol["purchase_number"] == "0360200048126000999"
    assert protocol["protocol_number"] == "ОК1"
    assert protocol["protocol_type"] == "intermediate"
    assert protocol["is_final"] is False
    assert protocol["final_price"] is None
    assert protocol["participants_count"] is None
    assert protocol["protocol_date"] == "2026-11-21T12:30:00+03:00"
    assert protocol["procedure_date"] == "2026-11-20T10:00:00+03:00"
    assert protocol["raw_data"]["commonInfo"]["purchaseNumber"] == "0360200048126000999"


def test_apply_protocol_updates_tender_and_creates_protocol_row():
    async def run():
        async with async_session_maker() as session:
            org = Organization(inn="6450000199", name="Тест-протокол ООО", role=OrganizationRole.CUSTOMER)
            session.add(org)
            await session.flush()

            tender = Tender(
                registry_number="0360200048126000999",
                title="Тест для протокола",
                subject="Тест",
                law=TenderLaw.FZ_44,
                customer_id=org.id,
            )
            session.add(tender)
            await session.commit()

            protocol = _parse_protocol_xml(_SAMPLE_PROTOCOL_XML.encode("utf-8"))
            result_tender = await apply_protocol(session, protocol)
            await session.commit()

            assert result_tender is not None
            assert result_tender.final_price == 86517.85
            assert result_tender.participants_count == 2

            from sqlalchemy import select
            rows = (
                await session.execute(
                    select(TenderProtocol).where(TenderProtocol.tender_id == tender.id)
                )
            ).scalars().all()
            assert len(rows) == 1
            assert rows[0].protocol_number == "ИЭА1"
            assert len(rows[0].commission_members) == 1
            assert len(rows[0].applications) == 2

            # Применение того же протокола повторно не плодит вторую строку
            # (апсерт по tender_id+protocol_type), а обновляет её.
            await apply_protocol(session, protocol)
            await session.commit()
            rows2 = (
                await session.execute(
                    select(TenderProtocol).where(TenderProtocol.tender_id == tender.id)
                )
            ).scalars().all()
            assert len(rows2) == 1

            # Безномерные протоколы одного типа, опубликованные в разные дни,
            # должны оставаться разными документами. Повтор того же документа
            # при этом обязан обновлять существующую строку.
            anonymous = {
                **protocol,
                "protocol_number": None,
                "source_document_guid": None,
                "source_type_code": "epProtocolNoNumber",
                "protocol_date": "2026-11-25T10:00:00+03:00",
            }
            await apply_protocol(session, anonymous)
            await apply_protocol(session, anonymous)
            another_day = {
                **anonymous,
                "protocol_date": "2026-11-26T10:00:00+03:00",
            }
            await apply_protocol(session, another_day)
            await session.commit()
            rows3 = (
                await session.execute(
                    select(TenderProtocol).where(TenderProtocol.tender_id == tender.id)
                )
            ).scalars().all()
            assert len(rows3) == 3

            # уборка
            for row in rows3:
                await session.delete(row)
            await session.delete(tender)
            await session.delete(org)
            await session.commit()

    asyncio.run(run())
