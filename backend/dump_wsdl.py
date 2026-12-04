"""
Отладочный скрипт: скачивает WSDL и связанные XSD-схемы с реального сервера
ЕИС через уже рабочий туннель/EIS_CURL_BINARY — чтобы найти ПОДТВЕРЖДЁННЫЙ
перечень допустимых значений documentType44/documentType223 (в т.ч. для
протоколов), а не гадать имя документа вслепую.

Запуск (в окне backend, из папки backend, туннель должен быть поднят):
    python dump_wsdl.py

Результат: wsdl_dump/ рядом со скриптом — все скачанные файлы. Пришлите
их содержимое (особенно те, где в имени/внутри встречается "documentType"
или "Type44"/"Type223").
"""

import asyncio
import os
import sys

sys.path.insert(0, ".")

from app.config import get_settings
from app.services.eis_client import EisClient


CANDIDATE_PATHS = [
    "/getDocsIP?xsd=getDocsIP-ws-api.xsd",
]


async def main() -> None:
    settings = get_settings()
    client = EisClient()
    os.makedirs("wsdl_dump", exist_ok=True)

    base = settings.eis_base_url.rstrip("/")
    for suffix in CANDIDATE_PATHS:
        url = base + suffix if not suffix.startswith("?") else base + suffix
        try:
            resp = await client.download(url)
        except Exception as exc:  # noqa: BLE001 — это разведочный скрипт
            print(f"{url} -> ОШИБКА: {exc}")
            continue
        print(f"{url} -> HTTP {resp.status_code}, {len(resp.body)} байт")
        if resp.status_code == 200 and resp.body:
            fname = "wsdl_dump/" + suffix.strip("/?").replace("?", "_").replace("/", "_") + ".xml"
            with open(fname, "wb") as f:
                f.write(resp.body)
            print(f"  сохранено: {fname}")


asyncio.run(main())
