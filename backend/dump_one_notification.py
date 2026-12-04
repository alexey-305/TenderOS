"""
Разовый отладочный скрипт: скачивает архив свежих извещений из ЕИС (тем же
способом, что и обычная синхронизация) и сохраняет ОДИН сырой XML-файл
извещения на диск — чтобы можно было посмотреть реальные имена тегов
(например, даты начала подачи заявок / подведения итогов / контактное лицо),
не меняя продуктовый код вслепую.

Запуск (в окне backend, с активированным venv):
    python dump_one_notification.py

Результат: notification_sample.xml рядом со скриптом — содержимое этого
файла нужно прислать для анализа реальных тегов.
"""

import asyncio
import io
import sys
import zipfile

sys.path.insert(0, ".")

from app.connectors.eis import _build_get_docs_by_org_region_envelope, EisConnector
from app.config import get_settings


async def main() -> None:
    settings = get_settings()
    connector = EisConnector()
    connector._require_config()

    exact_date = connector._default_exact_date()
    print(f"Ищу извещения за {exact_date}...")

    archive_urls = await connector._fetch_archive_urls(exact_date=exact_date)
    if not archive_urls:
        print("Архивов за эту дату нет — попробуйте дату на несколько дней раньше "
              "(поменяйте backend/app/connectors/eis.py:_exact_date_for timedelta "
              "временно, либо скажите мне и я подправлю скрипт).")
        return

    print(f"Найдено архивов: {len(archive_urls)}")
    response = await connector.client.download(archive_urls[0])
    if response.status_code != 200:
        print(f"Скачивание архива вернуло HTTP {response.status_code}")
        return

    with zipfile.ZipFile(io.BytesIO(response.body)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".xml")]
        if not names:
            print("В архиве не найдено XML-файлов")
            return
        raw = zf.read(names[0])

    with open("notification_sample.xml", "wb") as f:
        f.write(raw)

    print(f"Сохранено: notification_sample.xml ({len(raw)} байт) из файла {names[0]}")


asyncio.run(main())
