"""One-off full rebuild of the OpenSearch tender index from PostgreSQL.

Run from backend/: python -m app.reindex_search_index --batch-size 250
Use after changing index mappings/analyzers or when rebuilding a stale index.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.database import fresh_session
from app.models import Tender
from app.services.search_index import (
    IndexUnavailableError,
    build_documents_text,
    ensure_index,
    index_tender,
)

logger = logging.getLogger("search_index_rebuild")


async def reindex_all_tenders(batch_size: int = 250) -> int:
    await ensure_index()
    indexed = 0
    last_id: UUID | None = None

    async with fresh_session() as session:
        while True:
            stmt = (
                select(Tender)
                .options(selectinload(Tender.customer))
                .order_by(Tender.id)
                .limit(batch_size)
            )
            if last_id is not None:
                stmt = stmt.where(Tender.id > last_id)
            tenders = (await session.execute(stmt)).scalars().all()
            if not tenders:
                break

            for tender in tenders:
                documents_text = await build_documents_text(session, tender.id)
                await index_tender(
                    tender,
                    customer_name=tender.customer.name if tender.customer else None,
                    documents_text=documents_text,
                )
                indexed += 1

            last_id = tenders[-1].id
            logger.info("Переиндексировано %d закупок", indexed)

    return indexed


def main() -> None:
    parser = argparse.ArgumentParser(description="Полная переиндексация закупок в OpenSearch")
    parser.add_argument("--batch-size", type=int, default=250)
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size должен быть положительным числом")
    try:
        count = asyncio.run(reindex_all_tenders(args.batch_size))
    except IndexUnavailableError as exc:
        parser.exit(2, f"OpenSearch недоступен: {exc}\n")
    print(f"Готово: переиндексировано {count} закупок")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    main()
