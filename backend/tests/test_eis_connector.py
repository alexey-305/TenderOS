"""
Реальный разбор XML-извещения ЕИС (не мок). Покрывает два найденных по живой
обратной связи бага и три новых честно подтверждённых поля:

1. (2026-11-24) biddingDate разбирался в card.data, но никогда не переносился
   в итоговый defaults — Tender.procedure_date оставался NULL для КАЖДОЙ
   закупки, синхронизированной из ЕИС.
2. (2026-11-25) "исправление" №1 было неполным: реальный формат biddingDate/
   summarizingDate в ЕИС — xs:date СО СМЕЩЕНИЕМ БЕЗ ВРЕМЕНИ
   ("2026-12-02+04:00"), а не полный datetime. datetime.fromisoformat на
   такой строке кидает ValueError, поэтому даже после маппинга поле всё
   равно тихо оставалось None. Нужен _parse_date_only.
3. Новые поля (startDT / summarizingDate / contactPersonInfo+contactEMail+
   contactPhone) — структура тегов подтверждена на реальном извещении
   epNotificationEF2020 (выгружено через dump_one_notification.py 2026-11-25).
"""

from datetime import date, datetime

import pytest

from app.connectors.eis import EisConnector, _parse_notification_xml

# Структура тегов — настоящий (упрощённый до нужных узлов) слепок реального
# извещения epNotificationEF2020: обёртка ns1:export подтверждена ранее на
# 87 реальных файлах, а биты procedureInfo/purchaseResponsibleInfo ниже —
# точная копия расположения из реального XML от 2026-11-25 (включая формат
# дат без времени у biddingDate/summarizingDate).
_SAMPLE_NOTIFICATION_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ns1:export xmlns:ns1="http://zakupki.gov.ru/oos/export/1" xmlns:ns2="http://zakupki.gov.ru/oos/EPtypes/1">
<ns2:epNotificationEF2020>
  <commonInfo>
    <purchaseNumber>0163200000026000123</purchaseNumber>
    <purchaseObjectInfo>Поставка оргтехники</purchaseObjectInfo>
    <href>https://zakupki.gov.ru/epz/order/notice/ea44/view/common-info.html?regNumber=0163200000026000123</href>
    <publishDTInEIS>2026-11-20T10:00:00</publishDTInEIS>
    <placingWay>
      <code>EA</code>
      <name>Электронный аукцион</name>
    </placingWay>
    <ETP>
      <code>ETP_EETP</code>
      <name>РОСЭЛТОРГ (АО«ЕЭТП»)</name>
      <url>http://roseltorg.ru</url>
    </ETP>
  </commonInfo>
  <purchaseResponsibleInfo>
    <responsibleOrgInfo>
      <INN>6450000099</INN>
      <KPP>645001099</KPP>
      <fullName>Государственное учреждение "Тестовое"</fullName>
      <shortName>ГУ "Тестовое"</shortName>
      <postAddress>410000, Саратовская область, г. Саратов, ул. Тестовая, д. 1</postAddress>
    </responsibleOrgInfo>
    <responsibleInfo>
      <contactPersonInfo>
        <lastName>Усманова</lastName>
        <firstName>Алия</firstName>
        <middleName>Рифатовна</middleName>
      </contactPersonInfo>
      <contactEMail>UsmanovaAR@saratov.gov.ru</contactEMail>
      <contactPhone>8-8452-492429</contactPhone>
    </responsibleInfo>
  </purchaseResponsibleInfo>
  <notificationInfo>
    <procedureInfo>
      <collectingInfo>
        <startDT>2026-11-24T19:45:01+04:00</startDT>
        <endDT>2026-11-28T09:00:00</endDT>
      </collectingInfo>
      <biddingDate>2026-11-29+04:00</biddingDate>
      <summarizingDate>2026-12-01+04:00</summarizingDate>
    </procedureInfo>
    <contractConditionsInfo>
      <maxPriceInfo>
        <maxPrice>1234567.89</maxPrice>
        <currency>
          <code>RUB</code>
        </currency>
      </maxPriceInfo>
    </contractConditionsInfo>
    <customerRequirementsInfo>
      <customerRequirementInfo>
        <contractGuarantee>
          <part>10.0</part>
        </contractGuarantee>
      </customerRequirementInfo>
    </customerRequirementsInfo>
    <purchaseObjectsInfo>
      <notDrugPurchaseObjectsInfo>
        <purchaseObject>
          <KTRU>
            <code>21.20.23.199-00000068</code>
            <name>Пакет для сбора, хранения и транспортировки медицинских отходов</name>
            <OKPD2>
              <OKPDCode>21.20.23.199</OKPDCode>
              <OKPDName>Средства нелечебные прочие</OKPDName>
            </OKPD2>
          </KTRU>
          <name>Пакет для сбора, хранения и транспортировки медицинских отходов</name>
          <OKEI>
            <code>796</code>
            <nationalCode>шт</nationalCode>
            <name>Штука</name>
          </OKEI>
          <price>2.05</price>
          <quantity>
            <value>95000.00000000000</value>
          </quantity>
          <sum>194750.00</sum>
        </purchaseObject>
        <purchaseObject>
          <KTRU>
            <code>21.20.23.199-00000070</code>
            <name>Пакет для сбора, хранения отходов (малый)</name>
            <OKPD2>
              <OKPDCode>21.20.23.199</OKPDCode>
              <OKPDName>Средства нелечебные прочие</OKPDName>
            </OKPD2>
          </KTRU>
          <name>Пакет для сбора, хранения отходов (малый)</name>
          <OKEI>
            <code>796</code>
            <nationalCode>шт</nationalCode>
            <name>Штука</name>
          </OKEI>
          <price>1.10</price>
          <quantity>
            <value>20000.00000000000</value>
          </quantity>
          <sum>22000.00</sum>
        </purchaseObject>
      </notDrugPurchaseObjectsInfo>
    </purchaseObjectsInfo>
  </notificationInfo>
</ns2:epNotificationEF2020>
</ns1:export>
"""


def test_parse_notification_xml_extracts_dates_and_contact():
    card = _parse_notification_xml(_SAMPLE_NOTIFICATION_XML.encode("utf-8"))
    assert card.data["bidding_date"] == "2026-11-29+04:00"
    assert card.data["summarizing_date"] == "2026-12-01+04:00"
    assert card.data["submission_start_date"] == "2026-11-24T19:45:01+04:00"
    assert card.data["contact_person"] == "Усманова Алия Рифатовна"
    assert card.data["contact_email"] == "UsmanovaAR@saratov.gov.ru"
    assert card.data["contact_phone"] == "8-8452-492429"
    assert card.data["__source_xml__"].startswith('<?xml version="1.0"')
    assert "0163200000026000123" in card.data["__source_xml__"]


def test_extract_tender_defaults_maps_date_only_bidding_and_summarizing_dates():
    # Регрессия на баг №2: biddingDate/summarizingDate — xs:date без времени,
    # обычный datetime.fromisoformat на них падает и тихо возвращает None.
    #
    # 2026-11-27: правки пользователя (п.6) потребовали честно отличать
    # "время реально известно" от "только дата" — и запретили дорисовывать
    # фиктивные 00:00. Для procedure_date (аукцион) источник не даёт времени
    # вообще, но это электронный аукцион (placingWay=EA) с известным
    # submission_end_date, поэтому применяется задокументированное правило
    # "+2 часа после окончания подачи заявок": 2026-11-28T09:00:00 + 2ч =
    # 2026-11-28T11:00:00, has_time=True. Для results_date аналогичного
    # правила нет — остаётся честная дата без времени, has_time=False.
    card = _parse_notification_xml(_SAMPLE_NOTIFICATION_XML.encode("utf-8"))
    connector = EisConnector.__new__(EisConnector)  # defaults extraction не трогает сеть/клиент
    defaults = connector.extract_tender_defaults(card)

    # biddingDate передан источником как дата без времени. Сохраняем дату,
    # но не подставляем фиктивные 00:00 и не выводим время из дедлайна подачи.
    assert defaults["procedure_date"].date() == date(2026, 11, 29)
    assert defaults["procedure_date_has_time"] is False
    assert defaults["results_date"] == datetime(2026, 12, 1, 0, 0, 0, tzinfo=defaults["results_date"].tzinfo)
    assert defaults["results_date_has_time"] is False
    assert defaults["submission_start_date"] == datetime(2026, 11, 24, 19, 45, 1, tzinfo=defaults["submission_start_date"].tzinfo)
    # Заодно — не сломали уже рабочие поля, пока чинили это.
    assert defaults["submission_end_date"] == datetime(2026, 11, 28, 9, 0, 0)
    assert defaults["nmck"] == 1234567.89
    assert defaults["contact_person"] == "Усманова Алия Рифатовна"
    assert defaults["contact_email"] == "UsmanovaAR@saratov.gov.ru"
    assert defaults["contact_phone"] == "8-8452-492429"


def test_extract_tender_defaults_calculates_auction_time_two_hours_after_deadline():
    card = _parse_notification_xml(_SAMPLE_NOTIFICATION_XML.encode("utf-8"))
    # Для этого сценария источник передаёт biddingDate без времени,
    # а окончание подачи заявок — с точным временем в тот же день.
    card.data["bidding_date"] = "2026-11-28+04:00"
    card.data["submission_end_date"] = "2026-11-28T09:00:00+04:00"

    connector = EisConnector.__new__(EisConnector)
    defaults = connector.extract_tender_defaults(card)

    assert defaults["procedure_date"] == datetime.fromisoformat("2026-11-28T11:00:00+04:00")
    assert defaults["procedure_date_has_time"] is True


def test_extract_tender_defaults_parses_platform_and_contract_security():
    """
    commonInfo/ETP (площадка) и customerRequirementInfo/contractGuarantee/part
    (обеспечение исполнения контракта, % от НМЦК) — оба подтверждены реальным
    извещением пользователя, 2026-11-27 (правки, п.4.2 и п.5).
    """
    card = _parse_notification_xml(_SAMPLE_NOTIFICATION_XML.encode("utf-8"))
    connector = EisConnector.__new__(EisConnector)
    defaults = connector.extract_tender_defaults(card)

    assert defaults["source_url"] == (
        "https://zakupki.gov.ru/epz/order/notice/ea44/view/common-info.html?regNumber=0163200000026000123"
    )
    assert defaults["platform_name"] == "РОСЭЛТОРГ (АО«ЕЭТП»)"
    assert defaults["platform_url"] == "http://roseltorg.ru"
    # 1234567.89 * 10% = 123456.789 -> округляем до копеек
    assert defaults["contract_security_amount"] == 123456.79
    # "Обеспечение заявки" в реальном источнике не встречается вообще — не
    # придумываем значение.
    assert defaults["bid_security_amount"] is None


def test_parse_notification_xml_extracts_purchase_object_positions():
    # Структура позиций — точная копия реального извещения (notDrugPurchase-
    # ObjectsInfo/purchaseObject), присланного пользователем 2026-11-27.
    # Это не "лоты" в смысле 223-ФЗ, а построчные позиции одной закупки;
    # lot_number — порядковый номер позиции, не поле из источника.
    card = _parse_notification_xml(_SAMPLE_NOTIFICATION_XML.encode("utf-8"))
    assert len(card.lots) == 2

    first, second = card.lots
    assert first["lot_number"] == "1"
    assert first["subject"] == "Пакет для сбора, хранения и транспортировки медицинских отходов"
    assert first["okpd2"] == "21.20.23.199"
    assert first["ktru"] == "21.20.23.199-00000068"
    assert first["quantity"] == 95000.0
    assert first["unit"] == "шт"
    assert first["nmck"] == 194750.00

    assert second["lot_number"] == "2"
    assert second["quantity"] == 20000.0
    assert second["nmck"] == 22000.00



@pytest.mark.asyncio
async def test_list_tenders_fetches_all_competitive_44fz_notice_types(monkeypatch):
    from types import SimpleNamespace
    from datetime import datetime, timezone

    from app.connectors.base import RawTenderCard
    from app.connectors.eis import EisConnector

    connector = EisConnector()
    document_types = [
        "epNotificationEF2020",
        "epNotificationOK2020",
        "epNotificationZK2020",
        "epNotificationEP2020",
    ]
    connector.settings = SimpleNamespace(
        eis_token="test-token",
        eis_org_region="64",
        eis_document_types44=document_types,
        eis_document_type44="epNotificationEF2020",
    )
    requested = []

    async def fake_fetch_archive_urls(*, exact_date, document_type44=None, region=None):
        requested.append(document_type44)
        return [f"archive:{document_type44}"]

    async def fake_parse_archive(url):
        document_type = url.split(":", 1)[1]
        return [RawTenderCard(
            external_id=f"purchase-{document_type}",
            registry_number=f"purchase-{document_type}",
            data={"subject": f"Закупка {document_type}", "href": "https://example.invalid"},
            fetched_at=datetime.now(timezone.utc),
        )]

    monkeypatch.setattr(connector, "_fetch_archive_urls", fake_fetch_archive_urls)
    monkeypatch.setattr(connector, "_download_and_parse_archive", fake_parse_archive)

    refs = await connector.list_tenders(since=datetime(2026, 12, 1, tzinfo=timezone.utc))

    assert requested == document_types
    assert len(refs) == 4
    assert {ref.external_id for ref in refs} == {f"purchase-{kind}" for kind in document_types}
    assert await connector.get_tender_card(refs[0].external_id)


@pytest.mark.asyncio
async def test_list_tenders_deduplicates_same_purchase_from_multiple_document_types(monkeypatch):
    from types import SimpleNamespace
    from datetime import datetime, timezone

    from app.connectors.base import RawTenderCard
    from app.connectors.eis import EisConnector

    connector = EisConnector()
    connector.settings = SimpleNamespace(
        eis_token="test-token",
        eis_org_region="64",
        eis_document_types44=["epNotificationEF2020", "epNotificationOK2020"],
        eis_document_type44="epNotificationEF2020",
    )

    async def fake_fetch_archive_urls(*, exact_date, document_type44=None, region=None):
        return [f"archive:{document_type44}"]

    async def fake_parse_archive(url):
        return [RawTenderCard(
            external_id="same-purchase-number",
            registry_number="same-purchase-number",
            data={"subject": url, "href": "https://example.invalid"},
            fetched_at=datetime.now(timezone.utc),
        )]

    monkeypatch.setattr(connector, "_fetch_archive_urls", fake_fetch_archive_urls)
    monkeypatch.setattr(connector, "_download_and_parse_archive", fake_parse_archive)

    refs = await connector.list_tenders(since=datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert len(refs) == 1



def test_submission_start_date_date_only_flag():
    from app.connectors.eis import _parse_date_with_time_flag

    parsed, has_time = _parse_date_with_time_flag("2026-12-03")
    assert parsed is not None
    assert has_time is False


def test_eis_connector_accepts_multiple_configured_regions(monkeypatch):
    from app.config import get_settings
    from app.connectors.eis import EisConnector

    monkeypatch.setenv("EIS_ORG_REGION", "64")
    monkeypatch.setenv("EIS_ORG_REGIONS", "64,77,78,64")
    get_settings.cache_clear()
    try:
        connector = EisConnector()
        assert connector._regions() == ["64", "77", "78"]
    finally:
        get_settings.cache_clear()


def test_eis_connector_defaults_to_all_russian_regions(monkeypatch):
    from app.config import get_settings
    from app.connectors.eis import EisConnector

    monkeypatch.setenv("EIS_ORG_REGION", "")
    monkeypatch.setenv("EIS_ORG_REGIONS", "")
    get_settings.cache_clear()
    try:
        assert EisConnector()._regions() == ["99"]
    finally:
        get_settings.cache_clear()
