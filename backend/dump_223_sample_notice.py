"""
Честное получение ОДНОГО реального извещения 223-ФЗ через уже рабочий
getDocsIP/getDocsByOrgRegion (тот же токен/транспорт, что и для 44-ФЗ) —
subsystemType=RI223, documentType223 перебирается по реальным кодам из
справочника nsiDocumentTypes223 (purchaseNotice — общий "иной способ",
остальные — СМП-варианты), пока не найдётся реальный архив с документами.
Перебираются также несколько последних дней, если за вчера документов нет.

Запуск из backend/ (с уже настроенным .env — EIS_TOKEN/EIS_ORG_REGION те же,
что для 44-ФЗ, новый токен не нужен):

    python /путь/до/dump_223_sample_notice.py
"""

import asyncio
import io
import sys
import uuid
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "/home/claude/tender-aggregator/backend")  # поправьте под свой путь

from app.services.eis_client import EisClient


def _local(tag):
    return tag.split("}")[-1] if "}" in tag else tag


def build_envelope(*, token: str, region: str, document_type223: str, exact_date: str) -> str:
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
        <subsystemType>RI223</subsystemType>
        <documentType223>{document_type223}</documentType223>
        <periodInfo>
          <exactDate>{exact_date}</exactDate>
        </periodInfo>
      </selectionParams>
    </ws:getDocsByOrgRegionRequest>
  </soapenv:Body>
</soapenv:Envelope>"""


DOCUMENT_TYPES_TO_TRY = [
    "purchaseNotice",
    "purchaseNoticeAESMBO",
    "purchaseNoticeKESMBO",
    "purchaseNoticeZKESMBO",
    "purchaseNoticeZPESMBO",
]
DAYS_BACK_TO_TRY = [1, 2, 3, 5, 7]


async def main():
    client = EisClient()
    region = client.settings.eis_org_region
    if not region:
        print("EIS_ORG_REGION не задан в .env — возьмите тот же код КЛАДР, что используется для 44-ФЗ.")
        return

    for days_back in DAYS_BACK_TO_TRY:
        exact_date = (datetime.now(timezone.utc) - timedelta(days=days_back)).date().isoformat() + "+03:00"
        for doc_type in DOCUMENT_TYPES_TO_TRY:
            envelope = build_envelope(
                token=client.settings.eis_token, region=region, document_type223=doc_type, exact_date=exact_date
            )
            print(f"Пробую: documentType223={doc_type}, exactDate={exact_date} ...", end=" ")
            resp = await client.get_docs_ip(envelope)
            if resp.status_code != 200:
                print(f"HTTP {resp.status_code}:", resp.body[:300])
                continue
            root = ET.fromstring(resp.body)
            if next((e for e in root.iter() if _local(e.tag) == "noData"), None) is not None:
                print("noData")
                continue
            error_info = next((e for e in root.iter() if _local(e.tag) == "errorInfo"), None)
            if error_info is not None:
                msg = next((c.text for c in error_info if _local(c.tag) == "message"), None)
                print("errorInfo:", msg)
                continue

            archive_elems = [e for e in root.iter() if _local(e.tag) == "archiveUrl"]
            if not archive_elems:
                print("нет archiveUrl и нет noData/errorInfo — сырой ответ:", resp.body[:500])
                continue

            print(f"НАШЁЛ {len(archive_elems)} архив(ов)!")
            for archive_elem in archive_elems[:1]:  # хватит одного архива для образца
                url = archive_elem.text
                print("Скачиваю архив:", url)
                binary = await client.download(url)
                zf = zipfile.ZipFile(io.BytesIO(binary.body))
                names = zf.namelist()
                print(f"Файлов в архиве: {len(names)}. Сохраняю первый как образец.")
                sample_name = names[0]
                out_path = f"sample_223_{doc_type}.xml"
                with open(out_path, "wb") as f:
                    f.write(zf.read(sample_name))
                print(f"Сохранено: {out_path}")
            return  # нашли образец — останавливаемся

    print("\nНи один из перебранных кодов/дней не дал реальных документов. "
          "Возможно, в вашем регионе за этот период просто не было закупок этого типа — "
          "попробуйте увеличить DAYS_BACK_TO_TRY или проверить другой регион.")


asyncio.run(main())
