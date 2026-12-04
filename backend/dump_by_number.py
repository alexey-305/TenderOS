# Честно смотрим, что РЕАЛЬНО пришло из ЕИС для конкретной закупки (по номеру
# реестровой записи) — без каких-либо модификаций готового коннектора,
# используем его штатный list_tenders(since=...) и печатаем card.data
# (сырые строки до парсинга дат в extract_tender_defaults).
#
# Запускать из папки backend (там, где app/), с уже поднятым туннелем:
#   python dump_by_number.py <номер_извещения> [YYYY-MM-DD]
#
# Если дата публикации известна (как в карточке "Публикация: 20 нояб. 2026")
# — подставь её вторым аргументом, это намного быстрее одного запроса вместо
# перебора дней.

import asyncio
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, ".")

from app.connectors.eis import EisConnector


async def try_day(connector: EisConnector, day: datetime, number: str):
    refs = await connector.list_tenders(since=day)
    for ref in refs:
        if ref.registry_number == number or number in (ref.registry_number or ""):
            return ref
    return None


async def main():
    if len(sys.argv) < 2:
        print("Укажи номер извещения: python dump_by_number.py <номер> [YYYY-MM-DD]")
        return
    number = sys.argv[1]
    connector = EisConnector()

    if len(sys.argv) >= 3:
        days_to_try = [datetime.strptime(sys.argv[2], "%Y-%m-%d").replace(tzinfo=timezone.utc)]
    else:
        days_to_try = [datetime.now(timezone.utc) - timedelta(days=d) for d in range(0, 15)]

    found = None
    for day in days_to_try:
        print(f"Пробую {day.date()}...")
        try:
            found = await try_day(connector, day, number)
        except Exception as exc:
            print(f"  ошибка на {day.date()}: {exc}")
            continue
        if found:
            print(f"Нашёл на {day.date()}")
            break

    if not found:
        print("Не нашёл это извещение в проверенных днях.")
        return

    print("\n=== РЕЗУЛЬТАТ (как есть, до парсинга дат в коде) ===")
    for key in [
        "publish_dt",
        "submission_start_date",
        "submission_end_date",
        "bidding_date",
        "summarizing_date",
        "procedure_type",
        "subject",
    ]:
        print(f"{key}: {found.raw_payload.get(key)!r}")

    print("\nВесь словарь data целиком (на случай, если поле называется иначе, чем мы ждём):")
    for k, v in found.raw_payload.items():
        print(f"  {k}: {v!r}")


asyncio.run(main())
