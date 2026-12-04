# Смотрим напрямую в Postgres: сколько тендеров (из недавно засинканных,
# 44-ФЗ) реально имеют заполненные даты, и что лежит в строке конкретного
# номера, который мы только что проверили через dump_by_number.py.
#
# Запускать из папки backend: python check_db_dates.py [номер_извещения]

import asyncio
import sys

sys.path.insert(0, ".")

from sqlalchemy import select, func, and_
from app.database import fresh_session
from app.models import Tender


async def main():
    async with fresh_session() as s:
        total = (await s.execute(select(func.count(Tender.id)))).scalar_one()
        with_start = (await s.execute(select(func.count(Tender.id)).where(Tender.submission_start_date.isnot(None)))).scalar_one()
        with_proc = (await s.execute(select(func.count(Tender.id)).where(Tender.procedure_date.isnot(None)))).scalar_one()
        with_results = (await s.execute(select(func.count(Tender.id)).where(Tender.results_date.isnot(None)))).scalar_one()
        print(f"Всего тендеров: {total}")
        print(f"  submission_start_date заполнено: {with_start}")
        print(f"  procedure_date заполнено: {with_proc}")
        print(f"  results_date заполнено: {with_results}")

        if len(sys.argv) >= 2:
            number = sys.argv[1]
            t = (await s.execute(select(Tender).where(Tender.registry_number == number))).scalar_one_or_none()
            print(f"\n=== Тендер {number} ===")
            if t is None:
                print("НЕ НАЙДЕН в базе по этому registry_number!")
            else:
                print(f"id: {t.id}")
                print(f"registry_number: {t.registry_number}")
                print(f"publish_date: {t.publish_date}")
                print(f"submission_start_date: {t.submission_start_date}")
                print(f"submission_end_date: {t.submission_end_date}")
                print(f"procedure_date: {t.procedure_date}")
                print(f"results_date: {t.results_date}")
                print(f"updated_at: {getattr(t, 'updated_at', '(нет такого поля)')}")


asyncio.run(main())
