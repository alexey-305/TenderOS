"""
Честное обнаружение реального кода documentType223 для извещений 223-ФЗ
(аналог epNotificationEF2020 для 44-ФЗ) — через метод getNsi СУЩЕСТВУЮЩЕГО
сервиса getDocsIP, тем же токеном/транспортом, что уже рабочий для 44-ФЗ.
Структура подтверждена реальным XSD (getDocsIP-ws-api.xsd, строки 688-740):
getNsiRequest -> selectionParams{nsiCode223, nsiKind} -> архив со справочником
nsiDocumentTypes223.

Запускать из backend/ с уже настроенным .env (тот же EIS_TOKEN/EIS_BASE_URL/
EIS_CURL_BINARY, что используется для 44-ФЗ — новый токен НЕ нужен):

    python /путь/до/dump_223_doctypes.py
"""

import asyncio
import io
import sys
import uuid
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

sys.path.insert(0, "/home/claude/tender-aggregator/backend")  # заменится на ваш путь при запуске

from app.services.eis_client import EisClient


def _local(tag):
    return tag.split("}")[-1] if "}" in tag else tag


def build_envelope(token: str) -> str:
    request_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:ws="http://zakupki.gov.ru/fz44/get-docs-ip/ws">
  <soapenv:Header>
    <individualPerson_token>{token}</individualPerson_token>
  </soapenv:Header>
  <soapenv:Body>
    <ws:getNsiRequest>
      <index>
        <id>{request_id}</id>
        <createDateTime>{created_at}</createDateTime>
        <mode>PROD</mode>
      </index>
      <selectionParams>
        <nsiCode223>nsiDocumentTypes223</nsiCode223>
        <nsiKind>all</nsiKind>
      </selectionParams>
    </ws:getNsiRequest>
  </soapenv:Body>
</soapenv:Envelope>"""


async def main():
    client = EisClient()
    envelope = build_envelope(client.settings.eis_token)

    print("Отправляю getNsiRequest(nsiCode223=nsiDocumentTypes223)...")
    resp = await client.get_docs_ip(envelope)
    print("HTTP статус:", resp.status_code)

    if resp.status_code != 200:
        print("Тело ответа (ошибка):")
        print(resp.body[:2000])
        return

    root = ET.fromstring(resp.body)
    error_info = next((e for e in root.iter() if _local(e.tag) == "errorInfo"), None)
    if error_info is not None:
        print("Сервер вернул errorInfo:")
        for child in error_info:
            print(" ", _local(child.tag), "=", child.text)
        return

    if next((e for e in root.iter() if _local(e.tag) == "noData"), None) is not None:
        print("Сервер ответил noData — справочник не найден по этому коду.")
        return

    archive_elems = [e for e in root.iter() if _local(e.tag) == "archiveUrl"]
    if not archive_elems:
        print("Ни archiveUrl, ни errorInfo, ни noData не найдено. Сырой ответ:")
        print(resp.body[:3000])
        return

    for archive_elem in archive_elems:
        url = archive_elem.text
        print("Скачиваю архив:", url)
        binary = await client.download(url)
        print("HTTP статус скачивания:", binary.status_code)
        zf = zipfile.ZipFile(io.BytesIO(binary.body))
        for name in zf.namelist():
            out_path = name if name.endswith(".xml") else name + ".xml"
            content = zf.read(name).decode("utf-8", errors="replace")
            with open(out_path, "w", encoding="utf-8") as out_f:
                out_f.write(content)
            print(f"Сохранено целиком в: {out_path} ({len(content)} символов)")
            print("Ищу извещения (RI223 + 'звещ' в названии) прямо сейчас:")
            import xml.etree.ElementTree as ET2
            doc = ET2.fromstring(content)
            for item in doc.iter():
                if _local(item.tag) != "item":
                    continue
                fields = {_local(c.tag): c.text for c in item}
                if fields.get("subsystem") == "RI223" and fields.get("documentName") and "звещ" in fields["documentName"]:
                    print(" ", fields.get("documentType"), "->", fields.get("documentName"), "| distributedPublicly =", fields.get("distributedPublicly"))


asyncio.run(main())
