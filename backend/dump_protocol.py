"""
Отладочный скрипт: скачивает архив протоколов (documentType44=epProtocolEF2020Final,
подтверждено официальным справочником nsiDocumentTypes — см. dump_nsi.py) за
последние несколько дней и сохраняет один XML-файл протокола на диск, чтобы
увидеть реальную структуру перед написанием парсера.

Запуск (в окне backend, из папки backend, туннель должен быть поднят):
    python dump_protocol.py
"""

import asyncio
import io
import sys
import zipfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, ".")

from app.connectors.eis import EisConnector, _build_get_docs_by_org_region_envelope
from app.config import get_settings
import xml.etree.ElementTree as ET


def _local(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


async def main() -> None:
    settings = get_settings()
    connector = EisConnector()
    connector._require_config()

    # Протоколы итогов появляются не в день публикации извещения, а позже
    # (после даты аукциона) — поэтому пробуем несколько последних дней, а не
    # только вчера.
    for days_ago in range(1, 8):
        day = (datetime.now(timezone.utc) - timedelta(days=days_ago)).date()
        exact_date = f"{day.isoformat()}+03:00"
        envelope = _build_get_docs_by_org_region_envelope(
            token=settings.eis_token,
            region=settings.eis_org_region,
            subsystem_type="PRIZ",
            document_type44="epProtocolEF2020Final",
            exact_date=exact_date,
        )
        resp = await connector.client.get_docs_ip(envelope)
        print(f"{day}: HTTP {resp.status_code}")
        if resp.status_code != 200:
            continue
        root = ET.fromstring(resp.body)
        body = next((c for c in root if _local(c.tag) == "Body"), root)
        op_resp = next((c for c in body if _local(c.tag).endswith("getDocsByOrgRegionResponse")), None)
        if op_resp is None:
            print("  нет getDocsByOrgRegionResponse:", resp.body[:400])
            continue
        data_info = next((c for c in op_resp if _local(c.tag) == "dataInfo"), None)
        archive_urls = [c.text for c in data_info if _local(c.tag) == "archiveUrl"] if data_info is not None else []
        if not archive_urls:
            print("  архивов нет за эту дату (noData/ошибка):", ET.tostring(data_info, encoding="unicode")[:300] if data_info is not None else "?")
            continue

        print(f"  найдено архивов: {len(archive_urls)}")
        dl = await connector.client.download(archive_urls[0])
        if dl.status_code != 200:
            print(f"  скачивание не удалось: HTTP {dl.status_code}")
            continue
        with zipfile.ZipFile(io.BytesIO(dl.body)) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".xml")]
            if not names:
                print("  в архиве нет XML")
                continue
            raw = zf.read(names[0])
        with open("protocol_sample.xml", "wb") as f:
            f.write(raw)
        print(f"  СОХРАНЕНО: protocol_sample.xml ({len(raw)} байт) из {names[0]}")
        return

    print("За последние 7 дней протоколов не нашлось.")


asyncio.run(main())
