"""
Отладочный скрипт: вызывает getNsi (справочники ЕИС) с кодом nsiDocumentTypes
(44-ФЗ) и nsiDocumentTypes223 (223-ФЗ), скачивает архив(ы) со справочником и
сохраняет их на диск — чтобы по НАСТОЯЩЕМУ справочнику найти код типа
документа, отвечающего за протоколы (вместо гадания).

Из полученной XSD-схемы выяснилось: documentType44/documentType223 — это НЕ
фиксированный enum в самой схеме, а открытая строка, значения для которой
нужно брать из отдельного справочника nsiDocumentTypes/nsiDocumentTypes223
(через getNsi), причём разрешены только значения с
isDistributedPublicly=true / distributedPublicly=true.

Запуск (в окне backend, из папки backend, туннель должен быть поднят):
    python dump_nsi.py

Результат: nsi_dump/ рядом со скриптом.
"""

import asyncio
import io
import os
import sys
import uuid
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

sys.path.insert(0, ".")

from app.config import get_settings
from app.services.eis_client import EisClient


def _build_get_nsi_envelope(*, token: str, nsi_field: str, nsi_code: str) -> str:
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
        <{nsi_field}>{nsi_code}</{nsi_field}>
        <nsiKind>all</nsiKind>
      </selectionParams>
    </ws:getNsiRequest>
  </soapenv:Body>
</soapenv:Envelope>"""


def _local(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


async def main() -> None:
    settings = get_settings()
    client = EisClient()
    os.makedirs("nsi_dump", exist_ok=True)

    for nsi_field, nsi_code in [
        ("nsiCode44", "nsiDocumentTypes"),
        ("nsiCode223", "nsiDocumentTypes223"),
    ]:
        print(f"--- Запрос getNsi: {nsi_field}={nsi_code} ---")
        envelope = _build_get_nsi_envelope(token=settings.eis_token, nsi_field=nsi_field, nsi_code=nsi_code)
        resp = await client.get_docs_ip(envelope)
        if resp.status_code != 200:
            print(f"HTTP {resp.status_code}: {resp.body[:500]}")
            continue

        root = ET.fromstring(resp.body)
        body = next((c for c in root if _local(c.tag) == "Body"), root)
        nsi_resp = next((c for c in body if _local(c.tag).endswith("getNsiResponse")), None)
        if nsi_resp is None:
            print("Не найден getNsiResponse в ответе:", resp.body[:1000])
            continue

        data_info = next((c for c in nsi_resp if _local(c.tag) == "dataInfo"), None)
        if data_info is None:
            print("Нет dataInfo:", ET.tostring(nsi_resp, encoding="unicode")[:1000])
            continue

        archive_infos = [c for c in data_info if _local(c.tag) == "nsiArchiveInfo"]
        if not archive_infos:
            print("noData или ошибка:", ET.tostring(data_info, encoding="unicode")[:1000])
            continue

        for info in archive_infos:
            url = next((_local(c.tag) == "archiveUrl" and c.text for c in info if _local(c.tag) == "archiveUrl"), None)
            name = next((c.text for c in info if _local(c.tag) == "archiveName"), None)
            print(f"  архив: {name} -> {url}")
            if not url:
                continue
            dl = await client.download(url)
            if dl.status_code != 200:
                print(f"    скачивание не удалось: HTTP {dl.status_code}")
                continue
            try:
                with zipfile.ZipFile(io.BytesIO(dl.body)) as zf:
                    for member in zf.namelist():
                        out_path = os.path.join("nsi_dump", f"{nsi_code}__{os.path.basename(member)}")
                        with open(out_path, "wb") as f:
                            f.write(zf.read(member))
                        print(f"    сохранено: {out_path}")
            except zipfile.BadZipFile:
                out_path = os.path.join("nsi_dump", f"{nsi_code}_raw.bin")
                with open(out_path, "wb") as f:
                    f.write(dl.body)
                print(f"    не ZIP, сохранено как есть: {out_path}")


asyncio.run(main())
