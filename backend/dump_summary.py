"""
Отладочный скрипт: проходит по всем извещениям из сегодняшнего/вчерашнего
архива ЕИС и печатает короткую сводку — какие ключевые поля (startDT,
biddingDate, summarizingDate, контакты) реально присутствуют у каждого, без
выгрузки целых XML-файлов. Нужен, чтобы отличить "баг в коде" от "у этой
закупки правда нет такого поля в извещении".

Запуск (в окне backend, из папки backend):
    python dump_summary.py
"""

import asyncio
import sys

sys.path.insert(0, ".")

from app.connectors.eis import EisConnector


async def main() -> None:
    connector = EisConnector()
    connector._require_config()

    refs = await connector.list_tenders()
    print(f"Всего извещений в сегодняшнем/вчерашнем архиве: {len(refs)}\n")

    for ref in refs:
        card = await connector.get_tender_card(ref.external_id)
        d = card.data
        print(f"--- {card.registry_number} | {(d.get('subject') or '')[:60]} ---")
        print(f"  placing_way_code:      {d.get('placing_way_code')}")
        print(f"  submission_start_date: {d.get('submission_start_date')}")
        print(f"  submission_end_date:   {d.get('submission_end_date')}")
        print(f"  bidding_date:          {d.get('bidding_date')}")
        print(f"  summarizing_date:      {d.get('summarizing_date')}")
        print(f"  contact_person:        {d.get('contact_person')}")
        print(f"  contact_email:         {d.get('contact_email')}")
        print(f"  contact_phone:         {d.get('contact_phone')}")
        print()


asyncio.run(main())
